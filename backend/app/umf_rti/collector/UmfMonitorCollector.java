import com.rti.dds.monitor.system.SystemEntities;
import com.rti.dds.monitor.system.SystemEntityModel;
import com.rti.dds.monitor.system.SystemModel;
import com.rti.dds.monitor.system.SystemTypeManager;
import com.rti.dds.monitor.util.DdsInterfaceBean;
import com.rti.dds.monitor.util.XMLSerializable;

import java.io.BufferedOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.ObjectOutputStream;
import java.util.Collection;

/**
 * Headless equivalent of RTI Monitor / Admin Console "Save Data".
 *
 * Joins one DDS domain through RTI's own monitor library, lets it collect
 * discovery + monitoring statistics for N seconds, then writes the same
 * ".ser" the GUI writes (version string, entity count, entities) and an
 * entity XML dump.
 *
 * Args: <domainId> <seconds> <outDir> <qosLibrary> <qosProfile> <version>
 * Compiled with --release 8; runs on the image's bundled Java 11 JRE.
 */
public class UmfMonitorCollector {

    public static void main(String[] args) throws Exception {
        int domainId = Integer.parseInt(args[0]);
        int seconds = Integer.parseInt(args[1]);
        File outDir = new File(args[2]);
        String qosLibrary = args[3];
        String qosProfile = args[4];
        String version = args[5];
        outDir.mkdirs();

        // Must be set before the first participant is created.
        DdsInterfaceBean.getInstance().setDefaultQosLibraryAndProfile(qosLibrary, qosProfile);
        // Lets the monitor model remote endpoints from DDS built-in discovery
        // (no monitoring-statistics topics needed).
        DdsInterfaceBean.getInstance().setCreateBuiltinSubscriberListenersEnabled(true);

        // No Swing event thread in a headless run; must be set before getInstance().
        SystemEntities.useSwingPropertyChangeSupport = false;
        SystemEntities entities = SystemEntities.getInstance();
        // The GUI registers the entity model as the discovery listener before joining.
        DdsInterfaceBean.getInstance().addDdsEntityLifecycleListener(entities);
        // Same startup order as the Monitor GUI (DdsMonitorManager).
        entities.setSystemTypeManager(new SystemTypeManager());
        entities.createSystemStateCalculator();
        entities.joinDomain(domainId);
        System.out.println("joined domain " + domainId + ", collecting for " + seconds + "s");

        Thread.sleep(seconds * 1000L);

        // Pause live updates while we snapshot (same as the GUI's SaveData).
        entities.getSystemEntitiesDataReaderListener().setActivelyReading(false);

        Collection<SystemEntityModel> all = entities.getAllEntities();
        System.out.println("entities collected: " + all.size());
        for (SystemEntityModel e : all) {
            System.out.println("  entity: " + e.getClass().getSimpleName() + " | " + e.getShortDescription());
        }
        System.out.println("joined domains: " + entities.getJoinedDomains()
                + " ; participants: " + DdsInterfaceBean.getInstance().getCurrentDomainIds());

        // --- .ser: exactly the sequence SaveData$SaveLogic performs ---
        File ser = new File(outDir, "capture.ser");
        ObjectOutputStream out = new ObjectOutputStream(
                new BufferedOutputStream(new FileOutputStream(ser)));
        try {
            out.writeObject(version);
            out.writeInt(all.size());
            for (SystemEntityModel e : all) {
                out.writeObject(e);
            }
        } finally {
            out.close();
        }

        // --- XML: per-entity serializeToXML (XMLSerializable) ---
        SystemModel system = entities.getSystemModel();
        StringBuilder xml = new StringBuilder();
        if (system instanceof XMLSerializable) {
            xml.append(((XMLSerializable) system).serializeToXML(""));
        } else {
            for (SystemEntityModel e : all) {
                if (e instanceof XMLSerializable) {
                    xml.append(((XMLSerializable) e).serializeToXML(""));
                }
            }
        }
        java.nio.file.Files.write(new File(outDir, "capture_entities.xml").toPath(),
                xml.toString().getBytes("UTF-8"));

        System.out.println("wrote " + ser.getAbsolutePath() + " (" + ser.length() + " bytes)");
        System.out.flush();
        // The DDS threads are non-daemon; exit explicitly.
        System.exit(0);
    }
}
