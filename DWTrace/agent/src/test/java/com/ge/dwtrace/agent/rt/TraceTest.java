package com.ge.dwtrace.agent.rt;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Stream;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class TraceTest {

	@TempDir
	Path dir;

	@AfterEach
	void restoreDefaults() {
		Trace.configureForTesting(false, false, null, null, false, "");
	}

	/** Mimics the shape the agent reads from TranslatedDicomDataProducer. */
	public static class FakeProducer {
		private final Map<String, String> cacheElementRef = new LinkedHashMap<>();

		public Object getDataProducer() {
			return new Object() {
				public String getStudyInstanceUid() {
					return "1.2.3.4";
				}

				public String getSopInstanceUid() {
					return "1.2.3.4.5";
				}
			};
		}

		public Object getTranslator() {
			return new Object() {
				public String getCode() {
					return "T1";
				}
			};
		}

		public Object getImageTranslator() {
			return null;
		}

		private Object getByElemName(String name) {
			return new Object() {
				public Object getDictionnaryElement() {
					return new Object() {
						public String getDicomTag() {
							return "00180060";
						}

						public String getVr() {
							return "DS";
						}
					};
				}

				public String getOverrideVr() {
					return null;
				}

				public String getFormula() {
					return null;
				}
			};
		}
	}

	public static class FakeAssociation {
		public String getAssociationUid() {
			return "assoc-9";
		}

		public String getCallingAet() {
			return "MR01";
		}

		public Set<String> getStudyInstanceUIDSet() {
			return Set.of("1.2.3.4");
		}
	}

	private List<String> lines(Sink sink) throws Exception {
		sink.close();
		List<String> out = new ArrayList<>();
		try (Stream<Path> files = Files.list(dir)) {
			for (Path file : (Iterable<Path>) files::iterator) {
				out.addAll(Files.readAllLines(file));
			}
		}
		return out;
	}

	@Test
	void disabledTraceDoesNothing() throws Exception {
		Sink sink = new Sink(dir, 10, 0, Trace.TAG_PREFIX);
		Trace.configureForTesting(false, false, sink, sink, false, "");

		assertFalse(Trace.tagEnter(new FakeProducer(), "cacheElementRef", "k"));
		Trace.tagExit(new FakeProducer(), false, "E", "element", null, "v", null);
		Trace.beginAssociation(new FakeAssociation(), 0);
		Trace.endAssociation(new IllegalStateException());

		assertTrue(lines(sink).isEmpty());
		assertEquals(0, Trace.cacheHits());
	}

	@Test
	void firstResolutionIsRecordedWithHashedIdentifiersAndNoValue() throws Exception {
		Sink sink = new Sink(dir, 10, 0, Trace.TAG_PREFIX);
		Trace.configureForTesting(true, false, sink, null, false, "pepper");

		Trace.tagExit(new FakeProducer(), false, "KVP", "element", null, "120", null);

		List<String> written = lines(sink);
		assertEquals(1, written.size());
		String event = written.get(0);
		assertTrue(event.contains("\"tag_path\":\"00180060\""));
		assertTrue(event.contains("\"outcome\":\"found\""));
		assertTrue(event.contains("\"study_ref\":\"8dee64798bcc0914\"".replace("8dee64798bcc0914", Trace.identifier("1.2.3.4"))));
		assertFalse(event.contains("1.2.3.4\""));
		assertFalse(event.contains("120"), "the value must never be written");
	}

	@Test
	void cachedReadsThrownReadsAndMissingSinkWriteNothing() throws Exception {
		Sink sink = new Sink(dir, 10, 0, Trace.TAG_PREFIX);
		Trace.configureForTesting(true, false, sink, null, false, "");
		FakeProducer producer = new FakeProducer();

		Trace.tagExit(producer, true, "KVP", "element", null, "120", null);
		Trace.tagExit(producer, false, "KVP", "element", null, null, new IllegalStateException("boom"));
		producer.cacheElementRef.put("KVP", "120");
		assertTrue(Trace.tagEnter(producer, "cacheElementRef", "KVP"));
		assertFalse(Trace.tagEnter(producer, "cacheElementRef", "Other"));

		assertTrue(lines(sink).isEmpty());
		assertEquals(1, Trace.cacheHits());
	}

	@Test
	void unknownObjectsDegradeToAnEventWithoutDetailsNeverToAnException() throws Exception {
		Sink sink = new Sink(dir, 10, 0, Trace.TAG_PREFIX);
		Trace.configureForTesting(true, false, sink, null, false, "");

		Trace.tagExit(new Object(), false, "KVP", "element", null, "", null);

		List<String> written = lines(sink);
		assertEquals(1, written.size());
		assertTrue(written.get(0).contains("\"outcome\":\"empty\""));
		assertFalse(written.get(0).contains("tag_path"));
		assertEquals(0, Trace.errors());
	}

	@Test
	void deferralIsRecognisedFromTheExceptionType() throws Exception {
		Sink sink = new Sink(dir, 10, 0, Trace.INGESTION_PREFIX);
		Trace.configureForTesting(false, true, null, sink, false, "");
		class IncompleteStudyException extends Exception {
			IncompleteStudyException(String message) {
				super(message);
			}
		}

		for (int i = 0; i < 3; i++) {
			Trace.beginAssociation(new FakeAssociation(), 1);
			Trace.endAssociation(new IncompleteStudyException("study 1.2.3.4 incomplete"));
		}
		Trace.beginAssociation(new FakeAssociation(), 1);
		Trace.endAssociation(new IllegalArgumentException("other"));

		List<String> written = lines(sink);
		assertEquals(1, written.size());
		assertTrue(written.get(0).contains("\"decision\":\"deferred\""));
		assertTrue(written.get(0).contains("\"reason\":\"incomplete_study\""));
		assertTrue(written.get(0).contains("\"calling_aet\":\"MR01\""));
		assertEquals(2, Trace.repeats());
	}

	@Test
	void listenerEventsAreBucketedPerMinuteSoAnOutageIsNotSuppressedForever() {
		String key = Trace.naturalKey("listener", "rejected", "storage_watermark_mbytes", null, null, 0);
		assertEquals(key, Trace.naturalKey("listener", "rejected", "storage_watermark_mbytes", null, null, 0));
		assertNotEquals(key, Trace.naturalKey("listener", "rejected", "storage_watermark_percent", null, null, 0));
		assertNotEquals(Trace.naturalKey("serphylink", "created", "ok", "a", "s", 0),
				Trace.naturalKey("serphylink", "created", "ok", "a", "s", 1));
	}

	@Test
	void identifiersAreHashedByDefaultAndRawOnRequest() {
		Trace.configureForTesting(false, false, null, null, false, "a");
		String hashed = Trace.identifier("1.2.3");
		Trace.configureForTesting(false, false, null, null, false, "b");
		assertNotEquals(hashed, Trace.identifier("1.2.3"));
		Trace.configureForTesting(false, false, null, null, true, "b");
		assertEquals("1.2.3", Trace.identifier("1.2.3"));
		assertNull(Trace.identifier(null));
	}

	@Test
	void jsonEscapesAndOmitsNulls() {
		Map<String, Object> map = new LinkedHashMap<>();
		map.put("a", "quote\" slash\\ nl\n tab\t");
		map.put("skipped", null);
		map.put("n", 3);
		map.put("list", List.of("x", 1));
		assertEquals("{\"a\":\"quote\\\" slash\\\\ nl\\n tab\\t\",\"n\":3,\"list\":[\"x\",1]}", Json.write(map));
	}

	@Test
	void sinkThatCannotWriteFailsSilentlyAndDropsLines() throws Exception {
		Path blocked = Files.createFile(dir.resolve("blocked"));
		Sink sink = new Sink(blocked, 10, 0, "x-");
		for (int i = 0; i < 50 && !sink.isFailed(); i++) {
			sink.offer("{\"n\":" + i + "}");
			Thread.sleep(20);
		}
		assertTrue(sink.isFailed());
		assertFalse(sink.offer("{\"late\":true}"));
		assertTrue(sink.dropped() >= 1);
		sink.close();
	}
}
