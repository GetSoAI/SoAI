/* SoAI - Nested tool media descriptor and signature traversal [frontend/assets/ts/features/chat/toolactivity/toolMediaTraversal.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';

const findToolMediaDescriptor = <Descriptor>(payload: JsonValue | undefined, path: string[], containerFields: readonly string[], decode: (record: JsonObject, path: string[]) => Descriptor | null): Descriptor | null => {
    if (!isJsonObject(payload)) return null;
    for (const field of containerFields) {
        const child = payload[field];
        if (isJsonObject(child)) {
            const descriptor = findToolMediaDescriptor(child, [...path, field], containerFields, decode);
            if (descriptor !== null) return descriptor;
        }
    }
    return decode(payload, path);
};

const collectToolMediaRecordSignatures = (payload: JsonValue | undefined, path: string[], containerFields: readonly string[], signatureForRecord: (record: JsonObject, path: string[]) => string | null): string[] => {
    if (!isJsonObject(payload)) return [];
    const signatures: string[] = [];
    const signature = signatureForRecord(payload, path);
    if (signature !== null) signatures.push(signature);
    for (const field of containerFields) {
        const child = payload[field];
        if (isJsonObject(child)) {
            signatures.push(...collectToolMediaRecordSignatures(child, [...path, field], containerFields, signatureForRecord));
        }
    }
    return signatures;
};

const buildToolMediaPathType = (path: readonly string[]): string => (path.length === 0 ? 'flat' : path.join('.'));

export { buildToolMediaPathType, collectToolMediaRecordSignatures, findToolMediaDescriptor };
