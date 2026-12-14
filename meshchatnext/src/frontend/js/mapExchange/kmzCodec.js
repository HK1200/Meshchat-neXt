// SPDX-License-Identifier: 0BSD

import JSZip from "jszip";
import { readKmlToFeatures, writeFeaturesToKml } from "./kmlCodec.js";
import {
    KML_HREF_TAG_RE,
    KmlSanitizeError,
    isAllowedDataImageHref,
    isRemoteHref,
    kmzEntryAllowed,
    sanitizeKmlText,
    unwrapCdataText,
} from "./kmlSanitize.js";

const MEBIBYTE = 1024 * 1024;
const ZIP_EOCD_SIGNATURE = 0x06054b50;
const ZIP_CENTRAL_FILE_SIGNATURE = 0x02014b50;
const ZIP_EOCD_BYTES = 22;
const ZIP_MAX_COMMENT_BYTES = 0xffff;

// Match the backend's default import budgets so local renderer imports cannot
// bypass the controls applied to managed overlays.
export const KMZ_IMPORT_LIMITS = Object.freeze({
    compressedBytes: 8 * MEBIBYTE,
    uncompressedBytes: 16 * MEBIBYTE,
    entryBytes: 16 * MEBIBYTE,
    entries: 512,
    images: 256,
    imageReferences: 256,
    features: 50_000,
    compressionRatio: 100,
    ratioMinimumBytes: MEBIBYTE,
    embeddedKmlCharacters: 32 * MEBIBYTE,
});

/**
 * Reject oversized local Files before FileReader makes an in-memory copy.
 * @param {number} size
 */
export function assertKmzCompressedSize(size) {
    if (!Number.isSafeInteger(size) || size < 0) {
        throw new KmlSanitizeError("invalid_kmz");
    }
    if (size > KMZ_IMPORT_LIMITS.compressedBytes) {
        throw new KmlSanitizeError("file_too_large");
    }
}

/**
 * @param {ArrayBuffer|ArrayBufferView} input
 * @returns {Uint8Array}
 */
function kmzBytes(input) {
    if (input instanceof ArrayBuffer) {
        return new Uint8Array(input);
    }
    if (ArrayBuffer.isView(input)) {
        return new Uint8Array(input.buffer, input.byteOffset, input.byteLength);
    }
    throw new KmlSanitizeError("invalid_kmz");
}

/**
 * Locate and validate the non-ZIP64 central directory before JSZip sees it.
 * Archives within the import budgets never need ZIP64 or multi-disk fields.
 * @param {Uint8Array} bytes
 */
function validateKmzCentralDirectory(bytes) {
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const firstCandidate = Math.max(0, bytes.byteLength - ZIP_EOCD_BYTES - ZIP_MAX_COMMENT_BYTES);
    let eocdOffset = -1;
    for (let offset = bytes.byteLength - ZIP_EOCD_BYTES; offset >= firstCandidate; offset -= 1) {
        if (view.getUint32(offset, true) !== ZIP_EOCD_SIGNATURE) {
            continue;
        }
        const commentBytes = view.getUint16(offset + 20, true);
        if (offset + ZIP_EOCD_BYTES + commentBytes === bytes.byteLength) {
            eocdOffset = offset;
            break;
        }
    }
    if (eocdOffset < 0) {
        throw new KmlSanitizeError("invalid_kmz");
    }

    const diskNumber = view.getUint16(eocdOffset + 4, true);
    const centralDisk = view.getUint16(eocdOffset + 6, true);
    const entriesOnDisk = view.getUint16(eocdOffset + 8, true);
    const entryCount = view.getUint16(eocdOffset + 10, true);
    const centralBytes = view.getUint32(eocdOffset + 12, true);
    const centralOffset = view.getUint32(eocdOffset + 16, true);
    if (
        diskNumber !== 0 ||
        centralDisk !== 0 ||
        entriesOnDisk !== entryCount ||
        entryCount === 0xffff ||
        centralBytes === 0xffffffff ||
        centralOffset === 0xffffffff ||
        entryCount > KMZ_IMPORT_LIMITS.entries ||
        centralOffset + centralBytes !== eocdOffset
    ) {
        throw new KmlSanitizeError(entryCount > KMZ_IMPORT_LIMITS.entries ? "kmz_too_many_entries" : "invalid_kmz");
    }

    let offset = centralOffset;
    let totalUncompressed = 0;
    let imageCount = 0;
    const decoder = new TextDecoder("utf-8");
    for (let index = 0; index < entryCount; index += 1) {
        if (offset + 46 > eocdOffset || view.getUint32(offset, true) !== ZIP_CENTRAL_FILE_SIGNATURE) {
            throw new KmlSanitizeError("invalid_kmz");
        }
        const flags = view.getUint16(offset + 8, true);
        const compression = view.getUint16(offset + 10, true);
        const compressedSize = view.getUint32(offset + 20, true);
        const uncompressedSize = view.getUint32(offset + 24, true);
        const nameBytes = view.getUint16(offset + 28, true);
        const extraBytes = view.getUint16(offset + 30, true);
        const commentBytes = view.getUint16(offset + 32, true);
        const diskStart = view.getUint16(offset + 34, true);
        const nextOffset = offset + 46 + nameBytes + extraBytes + commentBytes;
        if (
            nextOffset > eocdOffset ||
            diskStart !== 0 ||
            (flags & 0x1) !== 0 ||
            (compression !== 0 && compression !== 8) ||
            compressedSize === 0xffffffff ||
            uncompressedSize === 0xffffffff ||
            compressedSize > KMZ_IMPORT_LIMITS.compressedBytes ||
            uncompressedSize > KMZ_IMPORT_LIMITS.entryBytes
        ) {
            throw new KmlSanitizeError(
                uncompressedSize > KMZ_IMPORT_LIMITS.entryBytes ? "kmz_entry_too_large" : "invalid_kmz"
            );
        }

        totalUncompressed += uncompressedSize;
        if (totalUncompressed > KMZ_IMPORT_LIMITS.uncompressedBytes) {
            throw new KmlSanitizeError("kmz_uncompressed_too_large");
        }
        if (
            uncompressedSize > KMZ_IMPORT_LIMITS.ratioMinimumBytes &&
            (compressedSize === 0 || uncompressedSize / compressedSize > KMZ_IMPORT_LIMITS.compressionRatio)
        ) {
            throw new KmlSanitizeError("kmz_compression_ratio");
        }

        const name = decoder.decode(bytes.subarray(offset + 46, offset + 46 + nameBytes)).replace(/\\/g, "/");
        if (!name.endsWith("/") && /\.(png|jpe?g|gif|webp)$/i.test(name)) {
            imageCount += 1;
            if (imageCount > KMZ_IMPORT_LIMITS.images) {
                throw new KmlSanitizeError("kmz_too_many_images");
            }
        }
        offset = nextOffset;
    }
    if (offset !== eocdOffset) {
        throw new KmlSanitizeError("invalid_kmz");
    }
}

/**
 * Stream an entry through a byte counter so forged metadata cannot trigger an
 * unbounded `async()` materialization.
 * @param {import("jszip").JSZipObject} entry
 * @param {{ total: number }} budget
 * @returns {Promise<Uint8Array>}
 */
function readZipEntryBounded(entry, budget) {
    return new Promise((resolve, reject) => {
        const chunks = [];
        let entryBytes = 0;
        let settled = false;
        let stream;
        const fail = (error) => {
            if (settled) {
                return;
            }
            settled = true;
            stream?.pause();
            reject(error);
        };
        try {
            stream = entry.internalStream("uint8array");
            stream.on("data", (chunk) => {
                if (settled) {
                    return;
                }
                const data = chunk instanceof Uint8Array ? chunk : new Uint8Array(chunk);
                if (entryBytes + data.byteLength > KMZ_IMPORT_LIMITS.entryBytes) {
                    fail(new KmlSanitizeError("kmz_entry_too_large"));
                    return;
                }
                if (budget.total + data.byteLength > KMZ_IMPORT_LIMITS.uncompressedBytes) {
                    fail(new KmlSanitizeError("kmz_uncompressed_too_large"));
                    return;
                }
                entryBytes += data.byteLength;
                budget.total += data.byteLength;
                chunks.push(data);
            });
            stream.on("error", fail);
            stream.on("end", () => {
                if (settled) {
                    return;
                }
                settled = true;
                const output = new Uint8Array(entryBytes);
                let outputOffset = 0;
                for (const chunk of chunks) {
                    output.set(chunk, outputOffset);
                    outputOffset += chunk.byteLength;
                }
                resolve(output);
            });
            stream.resume();
        } catch (error) {
            fail(error);
        }
    });
}

/**
 * Bound feature creation before OpenLayers materializes every Placemark.
 * @param {string} kmlText
 */
function assertKmlFeatureCount(kmlText) {
    const parsed = new DOMParser().parseFromString(kmlText, "application/xml");
    const elements = parsed.querySelectorAll("*");
    let count = 0;
    for (let index = 0; index < elements.length; index += 1) {
        if (String(elements[index].localName || elements[index].tagName).toLowerCase() !== "placemark") {
            continue;
        }
        count += 1;
        if (count > KMZ_IMPORT_LIMITS.features) {
            throw new KmlSanitizeError("too_many_features");
        }
    }
}

/**
 * @param {Uint8Array} u8
 * @returns {string}
 */
function uint8ToBase64(u8) {
    const CHUNK = 0x8000;
    let binary = "";
    for (let i = 0; i < u8.length; i += CHUNK) {
        binary += String.fromCharCode.apply(null, u8.subarray(i, i + CHUNK));
    }
    return btoa(binary);
}

/**
 * @param {string} pathInZip
 * @returns {string}
 */
function guessMimeFromPath(pathInZip) {
    const ext = pathInZip.split(".").pop().toLowerCase();
    if (ext === "png") {
        return "image/png";
    }
    if (ext === "jpg" || ext === "jpeg") {
        return "image/jpeg";
    }
    if (ext === "gif") {
        return "image/gif";
    }
    if (ext === "webp") {
        return "image/webp";
    }
    return "application/octet-stream";
}

/**
 * @param {string} mime
 * @returns {string}
 */
function extFromMime(mime) {
    const m = String(mime || "").toLowerCase();
    if (m.includes("png")) {
        return "png";
    }
    if (m.includes("jpeg") || m.includes("jpg")) {
        return "jpg";
    }
    if (m.includes("gif")) {
        return "gif";
    }
    if (m.includes("webp")) {
        return "webp";
    }
    return "bin";
}

/**
 * @param {string} kmlPathInZip forward slashes, e.g. "folder/doc.kml"
 * @param {string} href
 * @returns {string|null} resolved path inside zip or null if external / invalid
 */
function isRemoteOrUnsafeHref(raw) {
    const h = String(raw || "").trim();
    if (!h) {
        return true;
    }
    if (isAllowedDataImageHref(h)) {
        return false;
    }
    return isRemoteHref(h) || h.toLowerCase().startsWith("data:");
}

export function resolveHrefToZipPath(kmlPathInZip, href) {
    const h = String(href).trim();
    if (!h || isRemoteHref(h) || h.toLowerCase().startsWith("data:")) {
        return null;
    }
    const base = kmlPathInZip.includes("/") ? kmlPathInZip.slice(0, kmlPathInZip.lastIndexOf("/") + 1) : "";
    const combined = (base + h).replace(/\\/g, "/");
    const segments = combined.split("/").filter((s) => s.length && s !== ".");
    const out = [];
    for (const s of segments) {
        if (s === "..") {
            if (!out.length) {
                return null;
            }
            out.pop();
        } else {
            out.push(s);
        }
    }
    return out.join("/");
}

/**
 * @param {import("jszip").default} zip
 * @returns {string|null}
 */
function findKmlEntryName(zip) {
    const names = Object.keys(zip.files).filter((n) => !zip.files[n].dir);
    const doc = names.find((n) => n.replace(/\\/g, "/").toLowerCase() === "doc.kml");
    if (doc) {
        return doc.replace(/\\/g, "/");
    }
    const kmls = names.map((n) => n.replace(/\\/g, "/")).filter((n) => n.toLowerCase().endsWith(".kml"));
    if (!kmls.length) {
        return null;
    }
    kmls.sort((a, b) => a.length - b.length);
    return kmls[0];
}

/**
 * @param {import("jszip").default} zip
 * @param {string} zipPath
 * @returns {import("jszip").JSZipObject|null}
 */
function zipFileInsensitive(zip, zipPath) {
    const norm = zipPath.replace(/\\/g, "/");
    let f = zip.file(norm);
    if (f) {
        return f;
    }
    const want = norm.toLowerCase();
    const keys = Object.keys(zip.files);
    const hit = keys.find((k) => !zip.files[k].dir && k.replace(/\\/g, "/").toLowerCase() === want);
    return hit ? zip.file(hit) : null;
}

/**
 * Embed zip-local icon paths as data: URIs so blob: URLs are not required (merge-safe).
 * @param {import("jszip").default} zip
 * @param {string} kmlText
 * @param {string} kmlEntryName
 * @returns {Promise<string>}
 */
async function rewriteKmlLocalHrefsToDataUrls(zip, kmlText, kmlEntryName, budget) {
    const matches = [];
    for (const match of kmlText.matchAll(KML_HREF_TAG_RE)) {
        const raw = unwrapCdataText(match[1]);
        if (isAllowedDataImageHref(raw) || isRemoteOrUnsafeHref(raw)) {
            continue;
        }
        matches.push({ full: match[0], raw });
        if (matches.length > KMZ_IMPORT_LIMITS.imageReferences) {
            throw new KmlSanitizeError("kmz_too_many_image_references");
        }
    }
    const rawToData = new Map();
    const entryToData = new Map();
    for (const { raw } of matches) {
        if (rawToData.has(raw)) {
            continue;
        }
        const zipPath = resolveHrefToZipPath(kmlEntryName, raw);
        if (!zipPath) {
            continue;
        }
        const entry = zipFileInsensitive(zip, zipPath);
        if (!entry) {
            continue;
        }
        if (!kmzEntryAllowed(zipPath)) {
            continue;
        }
        const mime = guessMimeFromPath(entry.name);
        if (!mime.startsWith("image/") || mime.includes("svg")) {
            continue;
        }
        const entryKey = entry.name.replace(/\\/g, "/");
        if (entryToData.has(entryKey)) {
            rawToData.set(raw, entryToData.get(entryKey));
            continue;
        }
        const image = await readZipEntryBounded(entry, budget);
        const data = `data:${mime};base64,${uint8ToBase64(image)}`;
        entryToData.set(entryKey, data);
        rawToData.set(raw, data);
    }
    let projectedCharacters = kmlText.length;
    for (const { full, raw } of matches) {
        const data = rawToData.get(raw);
        if (data) {
            projectedCharacters += `<href>${data}</href>`.length - full.length;
            if (projectedCharacters > KMZ_IMPORT_LIMITS.embeddedKmlCharacters) {
                throw new KmlSanitizeError("kmz_embedded_kml_too_large");
            }
        }
    }
    return kmlText.replace(KML_HREF_TAG_RE, (full, inner) => {
        const raw = unwrapCdataText(inner);
        if (isAllowedDataImageHref(raw)) {
            return `<href>${raw}</href>`;
        }
        const data = rawToData.get(raw);
        return data ? `<href>${data}</href>` : "";
    });
}

/**
 * @param {ArrayBuffer} arrayBuffer
 * @param {import("ol/proj").ProjectionLike} featureProjection
 * @returns {Promise<import("ol/Feature").default[]>}
 */
export async function readKmzToFeatures(arrayBuffer, featureProjection) {
    const bytes = kmzBytes(arrayBuffer);
    assertKmzCompressedSize(bytes.byteLength);
    validateKmzCentralDirectory(bytes);
    const zip = await JSZip.loadAsync(bytes);
    const names = Object.keys(zip.files).filter((n) => !zip.files[n].dir);
    for (const n of names) {
        const name = n.replace(/\\/g, "/");
        if (name.split("/").includes("..")) {
            throw new KmlSanitizeError("path_traversal");
        }
        if (!kmzEntryAllowed(name)) {
            // ArcGIS KMZ exports include unused .xsl balloon stylesheets.
            continue;
        }
    }
    const kmlName = findKmlEntryName(zip);
    if (!kmlName) {
        throw new KmlSanitizeError("kmz_missing_kml");
    }
    const entry = zip.file(kmlName);
    if (!entry) {
        throw new KmlSanitizeError("kmz_missing_kml");
    }
    const budget = { total: 0 };
    let kmlText = new TextDecoder("utf-8").decode(await readZipEntryBounded(entry, budget));
    const sanitized = sanitizeKmlText(kmlText, { zipLocalOk: true });
    assertKmlFeatureCount(sanitized.text);
    kmlText = await rewriteKmlLocalHrefsToDataUrls(zip, sanitized.text, kmlName, budget);
    const features = readKmlToFeatures(kmlText, featureProjection);
    if (features.length > KMZ_IMPORT_LIMITS.features) {
        throw new KmlSanitizeError("too_many_features");
    }
    return features;
}

/**
 * @param {import("ol/Feature").default[]} features
 * @param {import("ol/proj").ProjectionLike} featureProjection
 * @returns {Promise<Blob>}
 */
export async function writeFeaturesToKmzBlob(features, featureProjection) {
    let kml = writeFeaturesToKml(features, featureProjection);
    const zip = new JSZip();
    let n = 0;
    const dataUriRe = /<href>\s*(data:([^;]+);base64,([^<\s]+))\s*<\/href>/gi;
    kml = kml.replace(dataUriRe, (full, _dataUri, mime, b64) => {
        const ext = extFromMime(mime);
        if (ext === "bin") {
            return "";
        }
        const path = `files/mcx-embedded-${n++}.${ext}`;
        let bin;
        try {
            const binary = atob(String(b64).trim());
            bin = new Uint8Array(binary.length);
            for (let i = 0; i < binary.length; i++) {
                bin[i] = binary.charCodeAt(i);
            }
        } catch {
            return full;
        }
        zip.file(path, bin);
        return `<href>${path}</href>`;
    });
    zip.file("doc.kml", kml);
    return zip.generateAsync({ type: "blob", compression: "DEFLATE" });
}
