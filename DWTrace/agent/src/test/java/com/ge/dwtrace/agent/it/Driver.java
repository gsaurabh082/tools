package com.ge.dwtrace.agent.it;

import java.time.LocalDateTime;
import java.util.List;

import com.ge.health.services.dose.doselink.dicomlistener.producer.DicomStorageProducer;
import com.serphydose.dosewatchtranslator.beans.TranslatedDicomDataProducer;
import com.serphydose.link.jms.consumers.DicomAssociationMessagesConsumer;

/** Child-JVM program for AgentIT: exercises the stub DoseWatch classes. The agent, not this code, produces the trace. */
public final class Driver {

	private Driver() {
	}

	public static void main(String[] args) throws Exception {
		TranslatedDicomDataProducer producer = new TranslatedDicomDataProducer();
		String first = producer.getElement("Series Number");
		String second = producer.getElement("Series Number");
		producer.getElement("Missing");
		producer.getElement("Formula One");
		producer.getElements("Items");
		producer.getElements("Items");
		producer.getElementsIteration("Seq", "x", List.of());
		producer.getElement("Ref", "R1");
		try {
			producer.getElement("Boom");
		} catch (IllegalStateException expected) {
			System.out.println("boom-propagated");
		}
		System.out.println("values=" + first + "," + second);

		DicomAssociationMessagesConsumer consumer = new DicomAssociationMessagesConsumer();
		DicomAssociationMessagesConsumer.StubAssociation association = new DicomAssociationMessagesConsumer.StubAssociation();
		for (String scenario : List.of("filtered", "duplicates", "created", "skipped")) {
			consumer.run(association, 0, scenario);
		}
		for (int redelivery : new int[] { 1, 1, 2 }) {
			try {
				consumer.run(association, redelivery, "incomplete");
			} catch (DicomAssociationMessagesConsumer.IncompleteStudyException expected) {
				System.out.println("incomplete-propagated");
			}
		}

		DicomStorageProducer storage = new DicomStorageProducer();
		for (String strategy : List.of("mbytes", "percent")) {
			try {
				storage.verify(strategy);
			} catch (DicomStorageProducer.DicomJMSStorageException expected) {
				System.out.println("refusal-propagated");
			}
		}
		System.out.println("pixel=" + storage.enoughSpaceForPixelData(LocalDateTime.now()));
	}
}
