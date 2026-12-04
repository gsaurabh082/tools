package com.ge.dwtrace.agent.rt;

import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Instant;
import java.util.Collection;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicLong;
import java.util.logging.Level;
import java.util.logging.Logger;

/**
 * Facade called from the code the agent inserts into DoseWatch methods. Records metadata only (never DICOM values).
 * <p>
 * Every public method is safe to call from any thread, never throws and never blocks. Two independent flags:
 * {@code dwtrace.trace.enabled} (tag consumption events, {@code tag-trace-*.jsonl}) and
 * {@code dwtrace.trace.ingestion.enabled} (ingestion decisions, {@code ingestion-trace-*.jsonl}). Shared properties:
 * {@code dwtrace.trace.dir}, {@code dwtrace.trace.queue}, {@code dwtrace.trace.maxBytes}, {@code dwtrace.trace.identifiers}
 * (default false: study/SOP/association UIDs are written as salted hashes) and {@code dwtrace.trace.salt}.
 */
public final class Trace {

	public static final int SCHEMA_VERSION = 1;
	static final String TAG_PREFIX = "tag-trace-";
	static final String INGESTION_PREFIX = "ingestion-trace-";
	private static final int MAX_KEYS = 10_000;
	private static final Logger LOGGER = Logger.getLogger(Trace.class.getName());

	private static final AtomicLong CACHE_HITS = new AtomicLong();
	private static final AtomicLong REPEATS = new AtomicLong();
	private static final AtomicLong ERRORS = new AtomicLong();
	private static final Set<String> SEEN = Collections.synchronizedSet(new LinkedHashSet<>());
	private static final ThreadLocal<Object[]> ASSOCIATION = new ThreadLocal<>();
	private static final ThreadLocal<int[]> CLEANUP = new ThreadLocal<>();

	private static volatile boolean tagsEnabled = Boolean.getBoolean("dwtrace.trace.enabled");
	private static volatile boolean ingestionEnabled = Boolean.getBoolean("dwtrace.trace.ingestion.enabled");
	private static volatile boolean identifiers = Boolean.getBoolean("dwtrace.trace.identifiers");
	private static volatile String salt = System.getProperty("dwtrace.trace.salt", "");
	private static volatile Sink tagSink;
	private static volatile Sink ingestionSink;
	private static volatile String host = "";

	private Trace() {
	}

	public static boolean tagsEnabled() {
		return tagsEnabled;
	}

	public static boolean ingestionEnabled() {
		return ingestionEnabled;
	}

	public static long cacheHits() {
		return CACHE_HITS.get();
	}

	public static long repeats() {
		return REPEATS.get();
	}

	public static long errors() {
		return ERRORS.get();
	}

	// ------------------------------------------------------------------ tag consumption

	/** Entry of a translator element read. Returns true when the element is already cached (not a first resolution). */
	public static boolean tagEnter(Object self, String cacheField, String key) {
		if (!tagsEnabled) {
			return false;
		}
		try {
			Object map = Reflect.field(self, cacheField);
			boolean cached = map instanceof Map<?, ?> m && m.containsKey(key);
			if (cached) {
				CACHE_HITS.incrementAndGet();
			}
			return cached;
		} catch (Throwable t) { // NOSONAR tracing must never affect DoseWatch
			failure(t);
			return false;
		}
	}

	/** Exit of a translator element read. {@code ret} is the String or List returned; only its size is recorded. */
	public static void tagExit(Object self, boolean cached, String element, String scope, String refElement, Object ret,
			Throwable thrown) {
		if (!tagsEnabled || cached || thrown != null) {
			return;
		}
		try {
			Sink target = sink(true);
			if (target == null) {
				return;
			}
			Object def = Reflect.call(self, "getByElemName", element);
			Object dict = Reflect.call(def, "getDictionnaryElement");
			String tagPath = text(Reflect.call(dict, "getDicomTag"));
			Object override = Reflect.call(def, "getOverrideVr");
			String vr = text(override != null ? override : Reflect.call(dict, "getVr"));
			String source = null;
			if (Reflect.call(def, "getFormula") != null) {
				source = "formula";
			} else if (dict != null) {
				source = "SR".equals(vr) ? "sr" : "tag";
			}
			int count = ret instanceof Collection<?> c ? c.size() : (ret instanceof CharSequence s && s.length() > 0 ? 1 : 0);
			Object producer = Reflect.call(self, "getDataProducer");
			Map<String, Object> event = base("tag");
			event.remove("type");
			event.put("study_ref", identifier(text(Reflect.call(producer, "getStudyInstanceUid"))));
			event.put("sop_ref", identifier(text(Reflect.call(producer, "getSopInstanceUid"))));
			Object id = Reflect.call(producer, "getId");
			if (id instanceof Number) {
				event.put("message_id", id);
			}
			event.put("translator", text(Reflect.call(Reflect.call(self, "getTranslator"), "getCode")));
			event.put("image_translator", text(Reflect.call(Reflect.call(self, "getImageTranslator"), "getCode")));
			event.put("element", element);
			event.put("tag_path", tagPath);
			event.put("vr", vr);
			event.put("source", source);
			event.put("scope", scope);
			event.put("ref_element", refElement);
			event.put("outcome", count > 0 ? "found" : "empty");
			event.put("count", count);
			target.offer(Json.write(event));
		} catch (Throwable t) { // NOSONAR tracing must never affect DoseWatch
			failure(t);
		}
	}

	// ------------------------------------------------------------------ ingestion: SerphyLink association consumer

	public static void beginAssociation(Object association, int redelivery) {
		if (ingestionEnabled) {
			ASSOCIATION.set(new Object[] { association, redelivery });
		}
	}

	/** End of association processing; an Incomplete/Empty/PendingDicomDataRequest exception is a deferral (a retry follows). */
	public static void endAssociation(Throwable thrown) {
		try {
			if (!ingestionEnabled || thrown == null) {
				return;
			}
			String type = thrown.getClass().getSimpleName();
			String reason = type.contains("Incomplete") ? "incomplete_study" : type.contains("Empty") ? "empty_study"
					: type.contains("PendingDicomDataRequest") ? "pending_data_request" : null;
			if (reason == null) {
				return;
			}
			Object[] current = ASSOCIATION.get();
			Object association = current == null ? null : current[0];
			String message = String.valueOf(thrown.getMessage());
			List<String> studies = studies(association);
			List<String> matching = new java.util.ArrayList<>();
			for (String study : studies) {
				if (message.contains(study)) {
					matching.add(study);
				}
			}
			List<String> targets = matching.isEmpty() ? studies : matching;
			if (targets.isEmpty()) {
				ingest("serphylink", "deferred", reason, association, null, null, redelivery(), false);
			}
			for (String study : targets.subList(0, Math.min(5, targets.size()))) {
				ingest("serphylink", "deferred", reason, association, study, null, redelivery(), false);
			}
		} catch (Throwable t) { // NOSONAR tracing must never affect DoseWatch
			failure(t);
		} finally {
			ASSOCIATION.remove();
		}
	}

	public static void studyState(String studyUid, Object sopInstanceUids, Object state) {
		if (!ingestionEnabled || state == null || !"FULLY_FILTERED_OUT".equals(String.valueOf(state))) {
			return;
		}
		try {
			ingest("serphylink", "filtered_out", "fully_filtered", association(), studyUid,
					counts("expected", size(sopInstanceUids)), redelivery(), false);
		} catch (Throwable t) { // NOSONAR
			failure(t);
		}
	}

	public static void cleanupBegin() {
		if (ingestionEnabled) {
			CLEANUP.set(new int[1]);
		}
	}

	public static void removedOne() {
		int[] counter = CLEANUP.get();
		if (counter != null) {
			counter[0]++;
		}
	}

	public static void cleanupEnd(String studyUid, Object sopInstanceUids) {
		int[] counter = CLEANUP.get();
		CLEANUP.remove();
		if (!ingestionEnabled || counter == null) {
			return;
		}
		try {
			Map<String, Integer> counts = counts("expected", size(sopInstanceUids));
			counts.put("removed", counter[0]);
			// Runs inside the consumer's transaction: a rollback can still restore the rows.
			ingest("serphylink", "duplicates_removed", "too_many_objects", association(), studyUid, counts, redelivery(), true);
		} catch (Throwable t) { // NOSONAR
			failure(t);
		}
	}

	public static void messageCreated(Object dicomMessage, Throwable thrown) {
		if (!ingestionEnabled || thrown != null) {
			return;
		}
		try {
			Map<String, Integer> counts = new LinkedHashMap<>();
			Object expected = Reflect.call(dicomMessage, "getNumberOfExpectedImages");
			Object stored = Reflect.call(dicomMessage, "getNumberOfImages");
			Object missing = Reflect.call(dicomMessage, "getMissingSopInstanceUids");
			if (expected instanceof Number n) {
				counts.put("expected", n.intValue());
			}
			if (stored instanceof Number n) {
				counts.put("stored", n.intValue());
			}
			String missingText = text(missing);
			counts.put("missing", missingText == null || missingText.isEmpty() ? 0 : missingText.split(",").length);
			ingest("serphylink", "created", "ok", association(), text(Reflect.call(dicomMessage, "getStudyInstanceUid")), counts,
					redelivery(), true);
		} catch (Throwable t) { // NOSONAR
			failure(t);
		}
	}

	public static void dataRequestAck(Object sopInstanceUids, Object state) {
		if (!ingestionEnabled || state == null || !"COMPLETED".equals(String.valueOf(state))) {
			return;
		}
		try {
			Object association = association();
			List<String> studies = studies(association);
			ingest("serphylink", "skipped", "data_request_completed", association, studies.isEmpty() ? null : studies.get(0),
					counts("expected", size(sopInstanceUids)), redelivery(), false);
		} catch (Throwable t) { // NOSONAR
			failure(t);
		}
	}

	// ------------------------------------------------------------------ ingestion: dicom-listener

	public static void listenerStorageRefusal(String reason, Throwable thrown) {
		if (!ingestionEnabled || thrown == null || !thrown.getClass().getSimpleName().contains("DicomJMSStorageException")) {
			return;
		}
		try {
			ingest("listener", "rejected", reason, null, null, null, 0, false);
		} catch (Throwable t) { // NOSONAR
			failure(t);
		}
	}

	public static void listenerPixelData(Object keptPixelData) {
		if (!ingestionEnabled || !Boolean.FALSE.equals(keptPixelData)) {
			return;
		}
		try {
			ingest("listener", "pixel_data_dropped", "low_space_pixel_data", null, null, null, 0, false);
		} catch (Throwable t) { // NOSONAR
			failure(t);
		}
	}

	// ------------------------------------------------------------------ internals

	private static void ingest(String component, String decision, String reason, Object association, String studyUid,
			Map<String, Integer> counts, int redelivery, boolean preCommit) {
		String aet = text(Reflect.call(association, "getCallingAet"));
		String associationUid = text(Reflect.call(association, "getAssociationUid"));
		String key = naturalKey(component, decision, reason, associationUid, studyUid, redelivery);
		boolean first;
		synchronized (SEEN) {
			first = SEEN.add(key);
			if (first && SEEN.size() > MAX_KEYS) {
				SEEN.remove(SEEN.iterator().next());
			}
		}
		if (!first) {
			REPEATS.incrementAndGet();
			return;
		}
		Sink target = sink(false);
		if (target == null) {
			return;
		}
		Map<String, Object> event = base("ingestion");
		event.put("component", component);
		event.put("decision", decision);
		event.put("reason", reason);
		event.put("calling_aet", aet);
		event.put("association_ref", identifier(associationUid));
		event.put("study_ref", identifier(studyUid));
		if (counts != null && !counts.isEmpty()) {
			event.put("counts", counts);
		}
		event.put("redelivery", redelivery);
		if (preCommit) {
			event.put("pre_commit", true);
		}
		event.put("natural_key", key);
		target.offer(Json.write(event));
	}

	static String naturalKey(String component, String decision, String reason, String associationUid, String studyUid, int redelivery) {
		// Listener refusals carry no identifiers; bucket them per minute so a long outage is not suppressed after the first event.
		String bucket = associationUid == null && studyUid == null ? "|" + (System.currentTimeMillis() / 60_000) : "";
		return digest(String.join("|", component, decision, reason, String.valueOf(associationUid), String.valueOf(studyUid),
				String.valueOf(redelivery)) + bucket, false);
	}

	static String identifier(String value) {
		return value == null || identifiers ? value : digest(salt + value, true);
	}

	private static String digest(String raw, boolean usesSalt) {
		try {
			byte[] hash = MessageDigest.getInstance("SHA-256").digest(raw.getBytes(StandardCharsets.UTF_8));
			StringBuilder out = new StringBuilder(16);
			for (int i = 0; i < 8; i++) {
				out.append(String.format("%02x", hash[i]));
			}
			return out.toString();
		} catch (NoSuchAlgorithmException e) {
			return usesSalt ? null : "unavailable"; // never fall back to a raw identifier
		}
	}

	private static Map<String, Object> base(String type) {
		Map<String, Object> event = new LinkedHashMap<>();
		event.put("v", SCHEMA_VERSION);
		event.put("type", type);
		event.put("event_id", UUID.randomUUID().toString());
		event.put("ts", Instant.now().toString());
		event.put("host", host());
		return event;
	}

	private static Object association() {
		Object[] current = ASSOCIATION.get();
		return current == null ? null : current[0];
	}

	private static int redelivery() {
		Object[] current = ASSOCIATION.get();
		return current == null ? 0 : (Integer) current[1];
	}

	@SuppressWarnings("unchecked")
	private static List<String> studies(Object association) {
		Object set = Reflect.call(association, "getStudyInstanceUIDSet");
		if (set instanceof Collection<?> c) {
			List<String> out = new java.util.ArrayList<>();
			for (Object o : c) {
				if (o != null) {
					out.add(o.toString());
				}
			}
			return out;
		}
		return Collections.emptyList();
	}

	private static Map<String, Integer> counts(String key, int value) {
		Map<String, Integer> counts = new LinkedHashMap<>();
		counts.put(key, value);
		return counts;
	}

	private static int size(Object collection) {
		return collection instanceof Collection<?> c ? c.size() : 0;
	}

	private static String text(Object value) {
		return value == null ? null : value.toString();
	}

	private static Sink sink(boolean tags) {
		Sink current = tags ? tagSink : ingestionSink;
		if (current == null) {
			synchronized (Trace.class) {
				current = tags ? tagSink : ingestionSink;
				if (current == null) {
					Path dir = Paths.get(System.getProperty("dwtrace.trace.dir",
							Paths.get(System.getProperty("java.io.tmpdir"), "dwtrace").toString()));
					current = new Sink(dir, Integer.getInteger("dwtrace.trace.queue", 10_000),
							Long.getLong("dwtrace.trace.maxBytes", 104_857_600L), tags ? TAG_PREFIX : INGESTION_PREFIX);
					if (tags) {
						tagSink = current;
					} else {
						ingestionSink = current;
					}
					final Sink toFlush = current;
					// A normal JVM exit must not lose the last queued events.
					Runtime.getRuntime().addShutdownHook(new Thread(() -> {
						try {
							toFlush.close();
						} catch (InterruptedException e) {
							Thread.currentThread().interrupt();
						}
					}, "dwtrace-flush"));
				}
			}
		}
		return current.isFailed() ? null : current;
	}

	private static String host() {
		if (host.isEmpty()) {
			String name = System.getenv("HOSTNAME");
			if (name == null || name.isEmpty()) {
				name = System.getenv("COMPUTERNAME");
			}
			host = name == null ? "unknown" : name;
		}
		return host;
	}

	private static void failure(Throwable t) {
		if (ERRORS.getAndIncrement() % 1000 == 0) {
			LOGGER.log(Level.WARNING, "DWTrace failed to record an event ({0}); further failures are counted silently",
					t.getClass().getSimpleName());
		}
	}

	/** Test hook. */
	static void configureForTesting(boolean tags, boolean ingestion, Sink testTagSink, Sink testIngestionSink, boolean rawIdentifiers,
			String testSalt) {
		tagsEnabled = tags;
		ingestionEnabled = ingestion;
		tagSink = testTagSink;
		ingestionSink = testIngestionSink;
		identifiers = rawIdentifiers;
		salt = testSalt == null ? "" : testSalt;
		SEEN.clear();
		CACHE_HITS.set(0);
		REPEATS.set(0);
		ERRORS.set(0);
		ASSOCIATION.remove();
		CLEANUP.remove();
	}
}
