package com.ge.dwtrace.agent;

import static net.bytebuddy.matcher.ElementMatchers.named;
import static net.bytebuddy.matcher.ElementMatchers.takesArgument;
import static net.bytebuddy.matcher.ElementMatchers.takesArguments;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.lang.instrument.Instrumentation;
import java.net.URISyntaxException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Enumeration;
import java.util.jar.JarEntry;
import java.util.jar.JarFile;
import java.util.jar.JarOutputStream;

import com.ge.dwtrace.agent.advice.IngestionAdvice;
import com.ge.dwtrace.agent.advice.TagAdvice;

import net.bytebuddy.agent.builder.AgentBuilder;
import net.bytebuddy.description.method.MethodDescription;
import net.bytebuddy.description.type.TypeDescription;
import net.bytebuddy.dynamic.DynamicType;
import net.bytebuddy.matcher.ElementMatcher;
import net.bytebuddy.utility.JavaModule;

/**
 * DWTrace Java agent. Attach with {@code -javaagent:dwtrace-agent.jar[=key=value;...]}. It inserts small recording calls into
 * DoseWatch methods when their classes are loaded, so no DoseWatch source or build is changed.
 * <p>
 * With both flags off ({@code dwtrace.trace.enabled}, {@code dwtrace.trace.ingestion.enabled}) the agent installs nothing.
 * Agent arguments are applied as system properties: {@code tags=true|false}, {@code ingestion=true|false}, {@code dir=},
 * {@code salt=}, {@code identifiers=}, {@code queue=}, {@code maxBytes=}, {@code verbose=}.
 * A failure inside the agent is reported on stderr and never prevents the JVM from starting.
 */
public final class DwTraceAgent {

	private static final String TAG = "[dwtrace-agent] ";
	private static final String RT_PACKAGE = "com/ge/dwtrace/agent/rt/";

	private DwTraceAgent() {
	}

	public static void premain(String arguments, Instrumentation instrumentation) {
		install(arguments, instrumentation);
	}

	public static void agentmain(String arguments, Instrumentation instrumentation) {
		install(arguments, instrumentation);
	}

	static void install(String arguments, Instrumentation instrumentation) {
		try {
			applyArguments(arguments);
			boolean tags = Boolean.getBoolean("dwtrace.trace.enabled");
			boolean ingestion = Boolean.getBoolean("dwtrace.trace.ingestion.enabled");
			if (!tags && !ingestion) {
				System.err.println(TAG + "loaded; dwtrace.trace.enabled and dwtrace.trace.ingestion.enabled are both false, nothing instrumented");
				return;
			}
			appendRuntimeToBootstrap(instrumentation);
			AgentBuilder builder = new AgentBuilder.Default()
					.with(AgentBuilder.TypeStrategy.Default.DECORATE)
					.with(AgentBuilder.InitializationStrategy.NoOp.INSTANCE)
					.with(AgentBuilder.RedefinitionStrategy.DISABLED)
					.with(new Reporter(Boolean.getBoolean("dwtrace.agent.verbose")));
			if (tags) {
				builder = tagTransforms(builder);
			}
			if (ingestion) {
				builder = ingestionTransforms(builder);
			}
			builder.installOn(instrumentation);
			System.err.println(TAG + "installed (tags=" + tags + ", ingestion=" + ingestion + ", dir="
					+ System.getProperty("dwtrace.trace.dir", Paths.get(System.getProperty("java.io.tmpdir"), "dwtrace").toString()) + ")");
		} catch (Throwable t) { // NOSONAR the agent must never stop the application from starting
			System.err.println(TAG + "failed to install, DoseWatch continues without tracing: " + t);
		}
	}

	private static AgentBuilder tagTransforms(AgentBuilder builder) {
		ElementMatcher<MethodDescription> element = named("getElement").and(takesArguments(2)).and(takesArgument(1, named("java.util.List")));
		ElementMatcher<MethodDescription> reference = named("getElement").and(takesArguments(4));
		ElementMatcher<MethodDescription> iteration = named("getElementsIteration").and(takesArguments(3));
		ElementMatcher<MethodDescription> elements = named("getElements").and(takesArguments(2));
		return builder.type(named("com.serphydose.dosewatchtranslator.beans.TranslatedDicomDataProducer"))
				.transform(advice()
						.advice(element, TagAdvice.Element.class.getName())
						.advice(reference, TagAdvice.Reference.class.getName())
						.advice(iteration, TagAdvice.Iteration.class.getName())
						.advice(elements, TagAdvice.Elements.class.getName()));
	}

	private static AgentBuilder ingestionTransforms(AgentBuilder builder) {
		builder = builder.type(named("com.serphydose.link.jms.consumers.DicomAssociationMessagesConsumer"))
				.transform(advice()
						.advice(named("processAssociation").and(takesArguments(2)), IngestionAdvice.ProcessAssociation.class.getName())
						.advice(named("getStudyStateForRaw").and(takesArguments(2)), IngestionAdvice.StudyStateForRaw.class.getName())
						.advice(named("cleanDuplicateDicomObjectsInDatabase").and(takesArguments(2)),
								IngestionAdvice.CleanDuplicates.class.getName()));
		builder = builder.type(named("com.serphydose.link.jms.consumers.AbstractMessageConsumer"))
				.transform(advice().advice(named("storeAndMoveToAdvancedOperations").and(takesArguments(1)),
						IngestionAdvice.StoreMessage.class.getName()));
		builder = builder.type(named("com.ge.health.services.dose.link.qr.DicomDataRequestModel"))
				.transform(advice().advice(named("acknowledgeAssociation").and(takesArguments(1)),
						IngestionAdvice.AcknowledgeAssociation.class.getName()));
		builder = builder.type(named("com.serphydose.serphycommons.link.session.impl.DicomRawImageDAO"))
				.transform(advice().advice(named("removeImage").and(takesArguments(1)), IngestionAdvice.RemoveImage.class.getName()));
		return builder.type(named("com.ge.health.services.dose.doselink.dicomlistener.producer.DicomStorageProducer"))
				.transform(advice()
						.advice(named("calculateStorageRemainingInMBytes").and(takesArguments(1)), IngestionAdvice.WatermarkMBytes.class.getName())
						.advice(named("calculateStorageRemainingInPercentage").and(takesArguments(1)),
								IngestionAdvice.WatermarkPercent.class.getName())
						.advice(named("enoughSpaceForPixelData").and(takesArguments(1)), IngestionAdvice.PixelData.class.getName()));
	}

	private static AgentBuilder.Transformer.ForAdvice advice() {
		return new AgentBuilder.Transformer.ForAdvice().include(ClassLoader.getSystemClassLoader());
	}

	/**
	 * The runtime classes (package {@code rt}) are inserted into DoseWatch classes loaded by many class loaders (WildFly modules,
	 * Spring Boot). A jar holding only them is put on the bootstrap search path so every loader can resolve them; Byte Buddy stays
	 * out of it.
	 */
	private static void appendRuntimeToBootstrap(Instrumentation instrumentation) throws IOException, URISyntaxException {
		Path source = Paths.get(DwTraceAgent.class.getProtectionDomain().getCodeSource().getLocation().toURI());
		if (Files.isDirectory(source)) {
			throw new IOException("the agent must run from its jar, not from a class directory: " + source);
		}
		Path runtime = Files.createTempFile("dwtrace-rt-", ".jar");
		runtime.toFile().deleteOnExit();
		try (JarFile jar = new JarFile(source.toFile()); OutputStream out = Files.newOutputStream(runtime);
				JarOutputStream target = new JarOutputStream(out)) {
			for (Enumeration<JarEntry> entries = jar.entries(); entries.hasMoreElements();) {
				JarEntry entry = entries.nextElement();
				if (entry.getName().startsWith(RT_PACKAGE) && !entry.isDirectory()) {
					target.putNextEntry(new JarEntry(entry.getName()));
					try (InputStream in = jar.getInputStream(entry)) {
						in.transferTo(target);
					}
					target.closeEntry();
				}
			}
		}
		instrumentation.appendToBootstrapClassLoaderSearch(new JarFile(runtime.toFile()));
	}

	static void applyArguments(String arguments) {
		if (arguments == null || arguments.isBlank()) {
			return;
		}
		for (String pair : arguments.split(";")) {
			int eq = pair.indexOf('=');
			if (eq <= 0) {
				continue;
			}
			String key = pair.substring(0, eq).trim();
			String value = pair.substring(eq + 1).trim();
			switch (key) {
				case "tags" -> System.setProperty("dwtrace.trace.enabled", value);
				case "ingestion" -> System.setProperty("dwtrace.trace.ingestion.enabled", value);
				case "verbose" -> System.setProperty("dwtrace.agent.verbose", value);
				case "dir", "salt", "identifiers", "queue", "maxBytes" -> System.setProperty("dwtrace.trace." + key, value);
				default -> System.err.println(TAG + "ignoring unknown argument: " + key);
			}
		}
	}

	/** Prints one line per instrumented DoseWatch class (so attachment is verifiable) and every transformation error. */
	private static final class Reporter extends AgentBuilder.Listener.Adapter {
		private final boolean verbose;

		Reporter(boolean verbose) {
			this.verbose = verbose;
		}

		@Override
		public void onTransformation(TypeDescription type, ClassLoader loader, JavaModule module, boolean loaded,
				DynamicType dynamicType) {
			System.err.println(TAG + "instrumented " + type.getName());
		}

		@Override
		public void onError(String name, ClassLoader loader, JavaModule module, boolean loaded, Throwable throwable) {
			System.err.println(TAG + "could not instrument " + name + ": " + throwable);
		}

		@Override
		public void onDiscovery(String name, ClassLoader loader, JavaModule module, boolean loaded) {
			// intentionally quiet unless verbose
			if (verbose && name.startsWith("com.serphydose")) {
				System.err.println(TAG + "saw " + name);
			}
		}
	}
}
