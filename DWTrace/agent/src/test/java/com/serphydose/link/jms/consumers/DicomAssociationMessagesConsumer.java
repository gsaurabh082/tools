package com.serphydose.link.jms.consumers;

import java.util.Set;

import com.ge.health.services.dose.link.qr.DicomDataRequestModel;
import com.serphydose.serphycommons.link.session.impl.DicomRawImageDAO;

/** TEST STUB with the real class name and the private methods DWTrace instruments. */
public class DicomAssociationMessagesConsumer extends AbstractMessageConsumer {

	public enum StudyState {
		FULLY_FILTERED_OUT, STUDY_INCOMPLETE, OK
	}

	public static class IncompleteStudyException extends Exception {
		public IncompleteStudyException(String message) {
			super(message);
		}
	}

	public static class StubAssociation {
		public String getAssociationUid() {
			return "assoc-1";
		}

		public String getCallingAet() {
			return "CT01";
		}

		public Set<String> getStudyInstanceUIDSet() {
			return Set.of("1.2.840.99.1");
		}
	}

	private final DicomRawImageDAO rawImageDAO = new DicomRawImageDAO();
	private final DicomDataRequestModel dicomDataRequestModel = new DicomDataRequestModel();

	/** scenarios: filtered, duplicates, created, skipped, incomplete */
	public void run(StubAssociation association, int redelivery, String scenario) throws Exception {
		this.scenario = scenario;
		processAssociation(association, redelivery);
	}

	private String scenario;

	private void processAssociation(StubAssociation association, int redelivery) throws Exception {
		String study = "1.2.840.99.1";
		Set<String> sops = Set.of("1", "2", "3");
		switch (scenario) {
			case "filtered" -> getStudyStateForRaw(study, sops);
			case "duplicates" -> cleanDuplicateDicomObjectsInDatabase(study, sops);
			case "created" -> storeAndMoveToAdvancedOperations(new StubDicomMessage());
			case "skipped" -> dicomDataRequestModel.acknowledgeAssociation(java.util.List.of("1", "2"));
			case "incomplete" -> throw new IncompleteStudyException("study " + study + " is incomplete");
			default -> throw new IllegalArgumentException(scenario);
		}
	}

	private StudyState getStudyStateForRaw(String studyInstanceUid, Set<String> receivedSopInstances) {
		return StudyState.FULLY_FILTERED_OUT;
	}

	private void cleanDuplicateDicomObjectsInDatabase(String studyInstanceUid, Set<String> receivedSopInstanceUids) {
		rawImageDAO.removeImage(new Object());
		rawImageDAO.removeImage(new Object());
	}
}
