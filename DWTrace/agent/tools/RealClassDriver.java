import java.io.ByteArrayOutputStream;
import java.util.ArrayList;
import java.util.List;

import org.dcm4che3.data.Attributes;
import org.dcm4che3.data.Tag;
import org.dcm4che3.data.UID;
import org.dcm4che3.data.VR;
import org.dcm4che3.io.DicomOutputStream;

import com.serphydose.dosewatchtranslator.beans.TranslatedDicomDataProducer;
import com.serphydose.serphycommons.link.beans.DictionnaryElement;
import com.serphydose.serphycommons.link.beans.Translator;
import com.serphydose.serphycommons.link.beans.TranslatorElement;
import com.serphydose.serphycommons.link.beans.interfaces.DicomDataProducer;

/**
 * Runs the REAL DoseWatch TranslatedDicomDataProducer (from the project's compiled classes, unmodified) in a JVM that has the
 * DWTrace agent attached. Lives in DWTrace; nothing here is built into DoseWatch.
 */
public final class RealClassDriver {

	public static void main(String[] args) throws Exception {
		Attributes attributes = new Attributes();
		attributes.setString(Tag.Modality, VR.CS, "CT");
		attributes.setString(Tag.SeriesNumber, VR.IS, "5");
		ByteArrayOutputStream buffer = new ByteArrayOutputStream();
		try (DicomOutputStream out = new DicomOutputStream(buffer, UID.ExplicitVRLittleEndian)) {
			out.writeDataset(null, attributes);
		}
		byte[] data = buffer.toByteArray();
		DicomDataProducer message = new DicomDataProducer() {
			public byte[] getData() {
				return data;
			}

			public String getStudyInstanceUid() {
				return "1.2.840.99.1";
			}

			public String getAetProducer() {
				return "AET";
			}

			public String getSopClassUid() {
				return "1.2";
			}

			public String getSopInstanceUid() {
				return "1.2.840.99.1.5";
			}
		};
		Translator translator = new Translator();
		translator.setCode("REAL_CLASS_CHECK");
		translator.setElements(new ArrayList<>());
		translator.getElements().add(element("Series Number", "00200011", "IS"));
		translator.getElements().add(element("Absent Tag", "00189999", "IS"));
		TranslatedDicomDataProducer producer = new TranslatedDicomDataProducer(message, translator);

		String first = producer.getElement("Series Number");
		String second = producer.getElement("Series Number");
		String absent = producer.getElement("Absent Tag");
		List<String> list = producer.getElements("Series Number");
		System.out.println("RESULT first=" + first + " second=" + second + " absent='" + absent + "' list=" + list);
	}

	private static TranslatorElement element(String name, String tag, String vr) {
		TranslatorElement element = new TranslatorElement();
		element.setElementName(name);
		element.setDictionnaryElement(new DictionnaryElement());
		element.getDictionnaryElement().setDicomTag(tag);
		element.getDictionnaryElement().setVr(vr);
		return element;
	}
}
