package com.ge.dwtrace.agent.it;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.stream.Collectors;
import java.util.stream.Stream;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

/** Starts a real JVM with the built agent jar against stub DoseWatch classes and checks the files the agent writes. */
class AgentIT {

	private static final String STUDY_REF_FOR_PEPPER = "8dee64798bcc0914";

	@TempDir
	Path dir;

	private static final class Run {
		String out;
		String err;
	}

	private Run run(String agentArguments) throws Exception {
		File agent = new File("target/dwtrace-agent.jar");
		assertTrue(agent.isFile(), "build the agent jar first (mvn verify): " + agent.getAbsolutePath());
		Path java = Path.of(System.getProperty("java.home"), "bin", "java");
		Path out = Files.createTempFile(dir, "out", ".txt");
		Path err = Files.createTempFile(dir, "err", ".txt");
		Process process = new ProcessBuilder(java.toString(), "-javaagent:" + agent.getAbsolutePath() + "=" + agentArguments, "-cp",
				new File("target/test-classes").getAbsolutePath(), "com.ge.dwtrace.agent.it.Driver")
						.redirectOutput(out.toFile()).redirectError(err.toFile()).start();
		assertTrue(process.waitFor(60, TimeUnit.SECONDS), "child JVM did not finish");
		Run result = new Run();
		result.out = Files.readString(out, StandardCharsets.UTF_8);
		result.err = Files.readString(err, StandardCharsets.UTF_8);
		assertEquals(0, process.exitValue(), result.err);
		return result;
	}

	private Path traces() throws IOException {
		Path traces = dir.resolve("traces");
		Files.createDirectories(traces);
		return traces;
	}

	private List<JsonObject> events(String prefix) throws IOException {
		List<JsonObject> out = new ArrayList<>();
		Path traces = traces();
		try (Stream<Path> files = Files.list(traces)) {
			for (Path file : files.filter(f -> f.getFileName().toString().startsWith(prefix)).collect(Collectors.toList())) {
				for (String line : Files.readAllLines(file)) {
					out.add(JsonParser.parseString(line).getAsJsonObject());
				}
			}
		}
		return out;
	}

	private static JsonObject only(List<JsonObject> events, String field, String value) {
		List<JsonObject> found = events.stream().filter(e -> e.has(field) && value.equals(e.get(field).getAsString()))
				.collect(Collectors.toList());
		assertEquals(1, found.size(), field + "=" + value + " in " + events);
		return found.get(0);
	}

	@Test
	void agentRecordsTagReadsOnceAndLeavesBehaviourUnchanged() throws Exception {
		Run run = run("tags=true;ingestion=false;dir=" + traces() + ";salt=pepper");

		assertTrue(run.out.contains("values=5,5"), run.out);
		assertTrue(run.out.contains("boom-propagated"), "exceptions must pass through untouched: " + run.out);
		assertTrue(run.err.contains("instrumented com.serphydose.dosewatchtranslator.beans.TranslatedDicomDataProducer"), run.err);
		assertFalse(run.err.contains("could not instrument"), run.err);

		List<JsonObject> tags = events("tag-trace-");
		assertEquals(6, tags.size(), "Series Number is read twice but is one first resolution; Boom threw: " + tags);
		JsonObject series = only(tags, "element", "Series Number");
		assertEquals("00200011", series.get("tag_path").getAsString());
		assertEquals("IS", series.get("vr").getAsString());
		assertEquals("tag", series.get("source").getAsString());
		assertEquals("element", series.get("scope").getAsString());
		assertEquals("found", series.get("outcome").getAsString());
		assertEquals("STUB_TRANSLATOR", series.get("translator").getAsString());
		assertEquals(STUDY_REF_FOR_PEPPER, series.get("study_ref").getAsString());
		assertEquals(1304, series.get("message_id").getAsInt());
		assertEquals("empty", only(tags, "element", "Missing").get("outcome").getAsString());
		assertEquals("formula", only(tags, "element", "Formula One").get("source").getAsString());
		assertEquals("elements", only(tags, "element", "Items").get("scope").getAsString());
		assertEquals(2, only(tags, "element", "Seq").get("count").getAsInt());
		assertEquals("reference", only(tags, "element", "Ref").get("scope").getAsString());
		assertTrue(events("ingestion-trace-").isEmpty());
		try (Stream<Path> files = Files.list(traces())) {
			for (Path file : files.collect(Collectors.toList())) {
				assertFalse(Files.readString(file).contains("1.2.840.99.1"), "raw study UID must not be written: " + file);
			}
		}
	}

	@Test
	void agentRecordsIngestionDecisions() throws Exception {
		Run run = run("tags=false;ingestion=true;dir=" + traces() + ";salt=pepper");

		assertEquals(3, countOf(run.out, "incomplete-propagated"), run.out);
		assertEquals(2, countOf(run.out, "refusal-propagated"), run.out);
		assertTrue(run.out.contains("pixel=false"), run.out);
		for (String type : List.of("DicomAssociationMessagesConsumer", "AbstractMessageConsumer", "DicomDataRequestModel",
				"DicomRawImageDAO", "DicomStorageProducer")) {
			assertTrue(run.err.contains("instrumented ") && run.err.contains(type), type + " not instrumented: " + run.err);
		}
		assertFalse(run.err.contains("could not instrument"), run.err);

		List<JsonObject> events = events("ingestion-trace-");
		JsonObject filtered = only(events, "decision", "filtered_out");
		assertEquals("fully_filtered", filtered.get("reason").getAsString());
		assertEquals(3, filtered.getAsJsonObject("counts").get("expected").getAsInt());
		assertEquals("CT01", filtered.get("calling_aet").getAsString());
		assertEquals(STUDY_REF_FOR_PEPPER, filtered.get("study_ref").getAsString());
		assertNotNull(filtered.get("association_ref"));
		assertFalse(filtered.toString().contains("assoc-1"));

		JsonObject duplicates = only(events, "decision", "duplicates_removed");
		assertEquals(2, duplicates.getAsJsonObject("counts").get("removed").getAsInt());
		assertTrue(duplicates.get("pre_commit").getAsBoolean());

		JsonObject created = only(events, "decision", "created");
		assertEquals(12, created.getAsJsonObject("counts").get("expected").getAsInt());
		assertEquals(10, created.getAsJsonObject("counts").get("stored").getAsInt());
		assertEquals(2, created.getAsJsonObject("counts").get("missing").getAsInt());

		assertEquals("data_request_completed", only(events, "decision", "skipped").get("reason").getAsString());

		long deferred = events.stream().filter(e -> "deferred".equals(e.get("decision").getAsString())).count();
		assertEquals(2, deferred, "redelivery 1 happened twice (one event), redelivery 2 once");

		long rejected = events.stream().filter(e -> "rejected".equals(e.get("decision").getAsString())
				&& "listener".equals(e.get("component").getAsString())).count();
		assertEquals(2, rejected);
		assertEquals("low_space_pixel_data", only(events, "decision", "pixel_data_dropped").get("reason").getAsString());
		assertTrue(events("tag-trace-").isEmpty());
	}

	@Test
	void bothFlagsOffInstallsNothingAndWritesNothing() throws Exception {
		Run run = run("tags=false;ingestion=false;dir=" + traces());

		assertTrue(run.out.contains("values=5,5"), run.out);
		assertTrue(run.err.contains("nothing instrumented"), run.err);
		assertFalse(run.err.contains("instrumented com."), run.err);
		try (Stream<Path> files = Files.list(traces())) {
			assertEquals(0, files.count());
		}
	}

	private static int countOf(String text, String needle) {
		int count = 0;
		for (int i = text.indexOf(needle); i >= 0; i = text.indexOf(needle, i + 1)) {
			count++;
		}
		return count;
	}
}
