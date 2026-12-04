package com.ge.health.services.dose.doselink.dicomlistener.producer;

import java.time.LocalDateTime;
import java.util.Optional;

/** TEST STUB with the real class name and the methods DWTrace instruments. */
public class DicomStorageProducer {

	public static class DicomJMSStorageException extends Exception {
		public DicomJMSStorageException(String message) {
			super(message);
		}
	}

	public void verify(String strategy) throws DicomJMSStorageException {
		if ("mbytes".equals(strategy)) {
			calculateStorageRemainingInMBytes(Optional.empty());
		} else {
			calculateStorageRemainingInPercentage(Optional.empty());
		}
	}

	protected void calculateStorageRemainingInMBytes(Optional<Object> disk) throws DicomJMSStorageException {
		throw new DicomJMSStorageException("Out of resources, not enough space remaining");
	}

	protected void calculateStorageRemainingInPercentage(Optional<Object> disk) throws DicomJMSStorageException {
		throw new DicomJMSStorageException("Out of resources, not enough space remaining");
	}

	public boolean enoughSpaceForPixelData(LocalDateTime verificationTime) {
		return false;
	}
}
