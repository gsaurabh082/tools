package com.serphydose.dosewatchtranslator.beans;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * TEST STUB with the real class name and the method shapes the DWTrace agent instruments (public getElement(String, List),
 * private getElement(String, String, String, List), getElementsIteration, getElements) and the same cache fields. It only
 * exists in DWTrace's test tree; the real class is never modified.
 */
public class TranslatedDicomDataProducer {

	public static class Named {
		private final String code;

		public Named(String code) {
			this.code = code;
		}

		public String getCode() {
			return code;
		}
	}

	public static class Producer {
		public String getStudyInstanceUid() {
			return "1.2.840.99.1";
		}

		public String getSopInstanceUid() {
			return "1.2.840.99.1.5";
		}

		public Long getId() {
			return 1304L;
		}
	}

	public static class Dictionary {
		public String getDicomTag() {
			return "00200011";
		}

		public String getVr() {
			return "IS";
		}
	}

	public static class Element {
		private final String name;

		Element(String name) {
			this.name = name;
		}

		public Dictionary getDictionnaryElement() {
			return name.startsWith("Formula") ? null : new Dictionary();
		}

		public String getOverrideVr() {
			return null;
		}

		public String getFormula() {
			return name.startsWith("Formula") ? "Multiply(1,2)" : null;
		}
	}

	private final Producer dataProducer = new Producer();
	private final Named translator = new Named("STUB_TRANSLATOR");
	private Named imageTranslator = new Named("STUB_IMAGE_TRANSLATOR");
	private Map<String, String> cacheElementRef;
	private Map<String, List<String>> cacheElements;

	public Producer getDataProducer() {
		return dataProducer;
	}

	public Named getTranslator() {
		return translator;
	}

	public Named getImageTranslator() {
		return imageTranslator;
	}

	private Element getByElemName(String elemName) {
		return new Element(elemName);
	}

	public String getElement(String elemName) {
		return getElement(elemName, (List<TranslatedDicomDataProducer>) null);
	}

	public String getElement(String elemName, List<TranslatedDicomDataProducer> images) {
		if (cacheElementRef == null) {
			cacheElementRef = new HashMap<>();
		}
		if (!cacheElementRef.containsKey(elemName)) {
			if ("Boom".equals(elemName)) {
				throw new IllegalStateException("boom");
			}
			cacheElementRef.put(elemName, "Missing".equals(elemName) ? "" : "5");
		}
		return cacheElementRef.get(elemName);
	}

	public String getElement(String elemName, String refValue) {
		return getElement(elemName, null, refValue, null);
	}

	private String getElement(String elemName, String refElemName, String refValue, List<TranslatedDicomDataProducer> images) {
		if (cacheElementRef == null) {
			cacheElementRef = new HashMap<>();
		}
		String key = elemName + "|" + refValue;
		if (!cacheElementRef.containsKey(key)) {
			cacheElementRef.put(key, "ref-" + refValue);
		}
		return cacheElementRef.get(key);
	}

	public List<String> getElementsIteration(String elemName, String refValue, List<TranslatedDicomDataProducer> images) {
		if (cacheElements == null) {
			cacheElements = new HashMap<>();
		}
		String key = elemName + "|" + refValue;
		if (!cacheElements.containsKey(key)) {
			cacheElements.put(key, new ArrayList<>(List.of("a", "b")));
		}
		return cacheElements.get(key);
	}

	public List<String> getElements(String elemName) {
		return getElements(elemName, null);
	}

	public List<String> getElements(String elemName, List<TranslatedDicomDataProducer> images) {
		if (cacheElements == null) {
			cacheElements = new HashMap<>();
		}
		if (!cacheElements.containsKey(elemName)) {
			cacheElements.put(elemName, new ArrayList<>(List.of("7")));
		}
		return cacheElements.get(elemName);
	}
}
