// SPDX-License-Identifier: 0BSD

import { describe, expect, it } from "vitest";
import JSZip from "jszip";
import {
    assertKmzCompressedSize,
    KMZ_IMPORT_LIMITS,
    readKmzToFeatures,
} from "@/js/mapExchange/kmzCodec.js";

const MINIMAL_KML = `<?xml version="1.0"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document>
<Placemark><name>Safe</name><Point><coordinates>1,2,0</coordinates></Point></Placemark>
</Document></kml>`;
const TINY_PNG_BASE64 =
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=";

async function expectKmzError(promise, code) {
    await expect(promise).rejects.toMatchObject({ code });
}

describe("mapExchange KMZ resource limits", () => {
    it("rejects oversized Files before they are read", () => {
        expect(() => assertKmzCompressedSize(KMZ_IMPORT_LIMITS.compressedBytes)).not.toThrow();
        expect(() => assertKmzCompressedSize(KMZ_IMPORT_LIMITS.compressedBytes + 1)).toThrowError(
            expect.objectContaining({ code: "file_too_large" })
        );
    });

    it("rejects excessive central-directory entries", async () => {
        const zip = new JSZip();
        zip.file("doc.kml", MINIMAL_KML);
        for (let index = 0; index < KMZ_IMPORT_LIMITS.entries; index += 1) {
            zip.file(`unused-${index}.xsl`, "");
        }
        const archive = await zip.generateAsync({ type: "arraybuffer" });
        await expectKmzError(readKmzToFeatures(archive, "EPSG:3857"), "kmz_too_many_entries");
    });

    it("rejects excessive declared expansion and compression ratio", async () => {
        const aggregateZip = new JSZip();
        aggregateZip.file("doc.kml", MINIMAL_KML);
        const oneMebibyte = new Uint8Array(1024 * 1024);
        for (let index = 0; index < 17; index += 1) {
            aggregateZip.file(`unused-${index}.xsl`, oneMebibyte);
        }
        const aggregateArchive = await aggregateZip.generateAsync({
            type: "arraybuffer",
            compression: "DEFLATE",
        });
        await expectKmzError(
            readKmzToFeatures(aggregateArchive, "EPSG:3857"),
            "kmz_uncompressed_too_large"
        );

        const ratioZip = new JSZip();
        ratioZip.file("doc.kml", MINIMAL_KML);
        ratioZip.file("large.png", new Uint8Array(KMZ_IMPORT_LIMITS.ratioMinimumBytes + 1));
        const ratioArchive = await ratioZip.generateAsync({ type: "arraybuffer", compression: "DEFLATE" });
        await expectKmzError(readKmzToFeatures(ratioArchive, "EPSG:3857"), "kmz_compression_ratio");
    });

    it("rejects excessive images and feature creation", async () => {
        const imageZip = new JSZip();
        imageZip.file("doc.kml", MINIMAL_KML);
        for (let index = 0; index <= KMZ_IMPORT_LIMITS.images; index += 1) {
            imageZip.file(`images/${index}.png`, new Uint8Array());
        }
        const imageArchive = await imageZip.generateAsync({ type: "arraybuffer" });
        await expectKmzError(readKmzToFeatures(imageArchive, "EPSG:3857"), "kmz_too_many_images");

        const placemarks = "<Placemark/>".repeat(KMZ_IMPORT_LIMITS.features + 1);
        const featureZip = new JSZip();
        featureZip.file(
            "doc.kml",
            `<kml xmlns="http://www.opengis.net/kml/2.2"><Document>${placemarks}</Document></kml>`
        );
        const featureArchive = await featureZip.generateAsync({ type: "arraybuffer", compression: "DEFLATE" });
        await expectKmzError(readKmzToFeatures(featureArchive, "EPSG:3857"), "too_many_features");
    });

    it("bounds actual inflation and repeated image embedding", async () => {
        const forgedZip = new JSZip();
        const oversizedKml = `<kml><Document><!--${"x".repeat(
            KMZ_IMPORT_LIMITS.uncompressedBytes + 1
        )}--></Document></kml>`;
        forgedZip.file("doc.kml", oversizedKml);
        const forgedArchive = new Uint8Array(
            await forgedZip.generateAsync({ type: "arraybuffer", compression: "DEFLATE" })
        );
        const forgedView = new DataView(forgedArchive.buffer);
        let metadataForged = false;
        for (let offset = 0; offset <= forgedArchive.byteLength - 46; offset += 1) {
            if (forgedView.getUint32(offset, true) !== 0x02014b50) {
                continue;
            }
            const nameBytes = forgedView.getUint16(offset + 28, true);
            const name = new TextDecoder().decode(
                forgedArchive.subarray(offset + 46, offset + 46 + nameBytes)
            );
            if (name === "doc.kml") {
                // Simulate a forged central-directory size; the streamed byte counter must still stop inflation.
                forgedView.setUint32(offset + 24, MINIMAL_KML.length, true);
                metadataForged = true;
                break;
            }
        }
        expect(metadataForged).toBe(true);
        await expectKmzError(readKmzToFeatures(forgedArchive, "EPSG:3857"), "kmz_entry_too_large");

        const referenceZip = new JSZip();
        const hrefs = "<Style><IconStyle><Icon><href>icon.png</href></Icon></IconStyle></Style>".repeat(
            KMZ_IMPORT_LIMITS.imageReferences + 1
        );
        referenceZip.file("doc.kml", `<kml><Document>${hrefs}<Placemark/></Document></kml>`);
        referenceZip.file("icon.png", Uint8Array.from(atob(TINY_PNG_BASE64), (char) => char.charCodeAt(0)));
        const referenceArchive = await referenceZip.generateAsync({ type: "arraybuffer" });
        await expectKmzError(
            readKmzToFeatures(referenceArchive, "EPSG:3857"),
            "kmz_too_many_image_references"
        );

        const embeddingZip = new JSZip();
        const repeatedHrefs =
            "<Style><IconStyle><Icon><href>large.png</href></Icon></IconStyle></Style>".repeat(
                KMZ_IMPORT_LIMITS.imageReferences
            );
        embeddingZip.file("doc.kml", `<kml><Document>${repeatedHrefs}<Placemark/></Document></kml>`);
        embeddingZip.file("large.png", new Uint8Array(128 * 1024));
        const embeddingArchive = await embeddingZip.generateAsync({
            type: "arraybuffer",
            compression: "DEFLATE",
        });
        await expectKmzError(
            readKmzToFeatures(embeddingArchive, "EPSG:3857"),
            "kmz_embedded_kml_too_large"
        );
    });

    it("preserves a bounded KMZ with a local raster icon", async () => {
        const zip = new JSZip();
        zip.file(
            "doc.kml",
            MINIMAL_KML.replace(
                "<Point>",
                "<Style><IconStyle><Icon><href>images/icon.png</href></Icon></IconStyle></Style><Point>"
            )
        );
        zip.file("images/icon.png", Uint8Array.from(atob(TINY_PNG_BASE64), (char) => char.charCodeAt(0)));
        const archive = await zip.generateAsync({ type: "arraybuffer" });
        const features = await readKmzToFeatures(archive, "EPSG:3857");
        expect(features).toHaveLength(1);
        expect(String(features[0].get("name") || "")).toContain("Safe");
    });
});
