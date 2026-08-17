/**
 * pngParser.js
 * 
 * A pure JavaScript utility to parse a PNG ArrayBuffer and extract the V2 Character Card
 * metadata (stored in a tEXt or iTXt chunk with the keyword 'chara').
 */

export async function extractCharaFromPNG(fileOrBlob) {
    const arrayBuffer = await fileOrBlob.arrayBuffer();
    const MAX_BYTES = 8 * 1024 * 1024;
    if (arrayBuffer.byteLength > MAX_BYTES) {
        throw new Error('PNG is too large for browser-only import (8 MB max).');
    }
    const dataView = new DataView(arrayBuffer);

    // PNG Signature: 89 50 4E 47 0D 0A 1A 0A
    const signature = [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A];
    for (let i = 0; i < 8; i++) {
        if (dataView.getUint8(i) !== signature[i]) {
            throw new Error('Not a valid PNG file');
        }
    }

    let offset = 8;
    const decoder = new TextDecoder('utf-8');

    while (offset + 12 <= dataView.byteLength) {
        const length = dataView.getUint32(offset);
        offset += 4;
        if (offset + 4 + length + 4 > dataView.byteLength) {
            throw new Error('Truncated PNG chunk');
        }
        if (length > MAX_BYTES) {
            throw new Error('PNG chunk is too large');
        }

        // Chunk Type (4 bytes)
        const typeBytes = new Uint8Array(arrayBuffer, offset, 4);
        const type = String.fromCharCode(...typeBytes);
        offset += 4;

        // Chunk Data
        if (type === 'tEXt') {
            const dataBytes = new Uint8Array(arrayBuffer, offset, length);
            const nullIdx = dataBytes.indexOf(0);
            if (nullIdx !== -1) {
                const keyword = String.fromCharCode(...dataBytes.slice(0, nullIdx));
                if (keyword === 'chara') {
                    const textBytes = dataBytes.slice(nullIdx + 1);
                    // Tavern cards encode the JSON as base64 in the tEXt chunk
                    let text = String.fromCharCode(...textBytes);
                    try {
                        const decodedJsonStr = atob(text);
                        // Some tools utf8 encode the string before base64
                        const utf8Str = decodeURIComponent(escape(decodedJsonStr));
                        return JSON.parse(utf8Str);
                    } catch (_e) {
                        try {
                            return JSON.parse(atob(text));
                        } catch (err) {
                            throw new Error('Failed to parse chara data from tEXt chunk: ' + err.message);
                        }
                    }
                }
            }
        } else if (type === 'iTXt') {
            const dataBytes = new Uint8Array(arrayBuffer, offset, length);
            const nullIdx = dataBytes.indexOf(0);
            if (nullIdx !== -1) {
                const keyword = decoder.decode(dataBytes.slice(0, nullIdx));
                if (keyword === 'chara') {
                    // Skip compression flag, compression method, language tag, translated keyword
                    let textOffset = nullIdx + 1;
                    const isCompressed = dataBytes[textOffset] === 1;
                    textOffset += 2; // skip flag and method
                    
                    // skip language tag
                    while (textOffset < dataBytes.length && dataBytes[textOffset] !== 0) textOffset++;
                    textOffset++;
                    // skip translated keyword
                    while (textOffset < dataBytes.length && dataBytes[textOffset] !== 0) textOffset++;
                    textOffset++;

                    if (isCompressed) {
                        throw new Error('Compressed iTXt chara chunks are not supported in Mobile Mode. Use full-engine Studio import for PNG ccv3 / zTXt cards.');
                    } else {
                        const textBytes = dataBytes.slice(textOffset);
                        const text = decoder.decode(textBytes);
                        try {
                            const decodedJsonStr = atob(text);
                            const utf8Str = decodeURIComponent(escape(decodedJsonStr));
                            return JSON.parse(utf8Str);
                        } catch (_e) {
                            try {
                                return JSON.parse(text); // maybe it's not base64?
                            } catch (_err) {
                                throw new Error('Failed to parse chara data from iTXt chunk.');
                            }
                        }
                    }
                }
            }
        }

        // Move past data
        offset += length;
        // Skip CRC (4 bytes)
        offset += 4;
    }

    throw new Error('No "chara" chunk found in this PNG image.');
}
