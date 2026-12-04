package com.ge.health.services.dose.link.qr;

import java.util.List;

/** TEST STUB with the real class name and the method DWTrace instruments. */
public class DicomDataRequestModel {

	public enum DataRequestAcknowledgementState {
		NONE, PENDING, COMPLETED
	}

	public DataRequestAcknowledgementState acknowledgeAssociation(List<String> sopInstanceUidsInAssociation) {
		return DataRequestAcknowledgementState.COMPLETED;
	}
}
