package com.serphydose.link.jms.consumers;

/** TEST STUB with the real class name and the protected method DWTrace instruments. */
public abstract class AbstractMessageConsumer {

	public static class StubDicomMessage {
		public String getStudyInstanceUid() {
			return "1.2.840.99.1";
		}

		public Integer getNumberOfExpectedImages() {
			return 12;
		}

		public Integer getNumberOfImages() {
			return 10;
		}

		public String getMissingSopInstanceUids() {
			return "1.2.3,1.2.4";
		}
	}

	protected void storeAndMoveToAdvancedOperations(StubDicomMessage dicomMessage) throws Exception {
		if (dicomMessage == null) {
			throw new IllegalStateException("cannot store");
		}
	}
}
