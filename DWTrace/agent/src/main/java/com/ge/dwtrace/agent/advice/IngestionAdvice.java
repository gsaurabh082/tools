package com.ge.dwtrace.agent.advice;

import com.ge.dwtrace.agent.rt.Trace;

import net.bytebuddy.asm.Advice;
import net.bytebuddy.implementation.bytecode.assign.Assigner;

/** Code inlined into the SerphyLink association consumer, its collaborators and the dicom-listener storage producer. */
public final class IngestionAdvice {

	private IngestionAdvice() {
	}

	/** DicomAssociationMessagesConsumer.processAssociation(DicomAssociationMessage, int), private */
	public static final class ProcessAssociation {
		@Advice.OnMethodEnter(suppress = Throwable.class)
		public static void enter(@Advice.Argument(0) Object association, @Advice.Argument(1) int redelivery) {
			Trace.beginAssociation(association, redelivery);
		}

		@Advice.OnMethodExit(onThrowable = Throwable.class, suppress = Throwable.class)
		public static void exit(@Advice.Thrown Throwable thrown) {
			Trace.endAssociation(thrown);
		}
	}

	/** DicomAssociationMessagesConsumer.getStudyStateForRaw(String, Set), private; returns the StudyState enum */
	public static final class StudyStateForRaw {
		@Advice.OnMethodExit(onThrowable = Throwable.class, suppress = Throwable.class)
		public static void exit(@Advice.Argument(0) String studyUid, @Advice.Argument(1) Object sopInstanceUids,
				@Advice.Return(readOnly = true, typing = Assigner.Typing.DYNAMIC) Object state, @Advice.Thrown Throwable thrown) {
			if (thrown == null) {
				Trace.studyState(studyUid, sopInstanceUids, state);
			}
		}
	}

	/** DicomAssociationMessagesConsumer.cleanDuplicateDicomObjectsInDatabase(String, Set), private */
	public static final class CleanDuplicates {
		@Advice.OnMethodEnter(suppress = Throwable.class)
		public static void enter() {
			Trace.cleanupBegin();
		}

		@Advice.OnMethodExit(onThrowable = Throwable.class, suppress = Throwable.class)
		public static void exit(@Advice.Argument(0) String studyUid, @Advice.Argument(1) Object sopInstanceUids) {
			Trace.cleanupEnd(studyUid, sopInstanceUids);
		}
	}

	/** DicomRawImageDAO.removeImage(DicomRawImage): counted only while a cleanup is running on this thread */
	public static final class RemoveImage {
		@Advice.OnMethodExit(suppress = Throwable.class)
		public static void exit() {
			Trace.removedOne();
		}
	}

	/** AbstractMessageConsumer.storeAndMoveToAdvancedOperations(DicomMessage), protected */
	public static final class StoreMessage {
		@Advice.OnMethodExit(onThrowable = Throwable.class, suppress = Throwable.class)
		public static void exit(@Advice.Argument(0) Object dicomMessage, @Advice.Thrown Throwable thrown) {
			Trace.messageCreated(dicomMessage, thrown);
		}
	}

	/** DicomDataRequestModel.acknowledgeAssociation(List), returns DataRequestAcknowledgementState */
	public static final class AcknowledgeAssociation {
		@Advice.OnMethodExit(onThrowable = Throwable.class, suppress = Throwable.class)
		public static void exit(@Advice.Argument(0) Object sopInstanceUids,
				@Advice.Return(readOnly = true, typing = Assigner.Typing.DYNAMIC) Object state, @Advice.Thrown Throwable thrown) {
			if (thrown == null) {
				Trace.dataRequestAck(sopInstanceUids, state);
			}
		}
	}

	/** DicomStorageProducer.calculateStorageRemainingInMBytes(Optional), protected, throws DicomJMSStorageException */
	public static final class WatermarkMBytes {
		@Advice.OnMethodExit(onThrowable = Throwable.class, suppress = Throwable.class)
		public static void exit(@Advice.Thrown Throwable thrown) {
			Trace.listenerStorageRefusal("storage_watermark_mbytes", thrown);
		}
	}

	/** DicomStorageProducer.calculateStorageRemainingInPercentage(Optional), protected, throws DicomJMSStorageException */
	public static final class WatermarkPercent {
		@Advice.OnMethodExit(onThrowable = Throwable.class, suppress = Throwable.class)
		public static void exit(@Advice.Thrown Throwable thrown) {
			Trace.listenerStorageRefusal("storage_watermark_percent", thrown);
		}
	}

	/** DicomStorageProducer.enoughSpaceForPixelData(LocalDateTime), returns boolean (false: pixel data is dropped) */
	public static final class PixelData {
		@Advice.OnMethodExit(suppress = Throwable.class)
		public static void exit(@Advice.Return(readOnly = true, typing = Assigner.Typing.DYNAMIC) Object kept) {
			Trace.listenerPixelData(kept);
		}
	}
}
