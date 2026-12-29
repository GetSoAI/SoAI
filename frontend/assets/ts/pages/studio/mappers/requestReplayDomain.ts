/* SoAI - Studio recorded request replay mapping [frontend/assets/ts/pages/studio/mappers/requestReplayDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isStudioNoisePercent } from '@core/studio/noise.ts';
import { isStudioDeliveryFormat, isStudioDeliveryQuality } from '@core/studio/deliveryEncoding.ts';
import { isStudioSeedText, type StudioImageRequest, type StudioInputReference, type StudioOutputReference } from '@core/api/contracts/studioContracts.ts';
import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';

const text = (value: JsonValue | undefined): string | null => (typeof value === 'string' && value !== '' ? value : null);

const reference = (value: JsonValue | undefined): StudioInputReference | null => {
    if (!isJsonObject(value)) return null;
    const path = text(value['workspace_path']);
    if (path === null) return null;
    const sha = text(value['expected_sha256']);
    return { workspacePath: path, ...(sha === null ? {} : { expectedSha256: sha }) };
};

const outputReference = (value: JsonValue | undefined): StudioOutputReference | null => {
    if (!isJsonObject(value)) return null;
    const taskId = text(value['task_id']);
    const index = value['index'];
    return taskId !== null && typeof index === 'number' ? { taskId, index } : null;
};

const geometry = (value: JsonValue | undefined): { width: number; height: number } | null => (isJsonObject(value) && typeof value['width'] === 'number' && typeof value['height'] === 'number' ? { width: value['width'], height: value['height'] } : null);

const delivery = (requested: JsonObject): { outputSize?: { width: number; height: number }; followUpUpscale?: { model: string; outputSize: { width: number; height: number } } } => {
    const outputSize = geometry(requested['output_size']);
    if (outputSize !== null) return { outputSize };
    const followUp = requested['follow_up_upscale'];
    if (!isJsonObject(followUp)) return {};
    const model = text(followUp['model']);
    const size = geometry(followUp['output_size']);
    return model === null || size === null ? {} : { followUpUpscale: { model, outputSize: size } };
};

const objectOf = (value: JsonValue | undefined): JsonObject => (isJsonObject(value) ? structuredClone(value) : {});

const replayRequest = (requested: JsonObject, totalCount: number | null): StudioImageRequest | null => {
    const operation = requested['operation'];
    const model = text(requested['model']);
    const noisePercent = requested['noise_percent'];
    const deliveryFormat = requested['delivery_format'];
    const deliveryQuality = requested['delivery_quality'];
    if (model === null || (noisePercent !== undefined && !isStudioNoisePercent(noisePercent))) return null;
    if (deliveryFormat !== undefined && !isStudioDeliveryFormat(deliveryFormat)) return null;
    if (deliveryQuality !== undefined && (deliveryFormat === undefined || deliveryFormat === 'default' || !isStudioDeliveryQuality(deliveryQuality))) return null;
    const outputSettings = { ...(noisePercent === undefined ? {} : { noisePercent }), ...(deliveryFormat === undefined ? {} : { deliveryFormat }), ...(deliveryQuality === undefined ? {} : { deliveryQuality }) };
    const parameters = objectOf(requested['parameters']);
    delete parameters['image_count'];
    const overrides = objectOf(requested['overrides']);
    const sourceOutput = outputReference(requested['source_output']);
    if (operation === 'image_upscale') {
        const source = reference(requested['source']);
        const target = geometry(requested['target']);
        if (source === null || target === null) return null;
        return { operation, model, parameters, overrides, source, target, ...outputSettings, ...(sourceOutput === null ? {} : { sourceOutput }) };
    }
    const prompt = typeof requested['prompt'] === 'string' ? requested['prompt'] : '';
    const recordedTotal = typeof requested['total_count'] === 'number' ? requested['total_count'] : 1;
    const common = { model, parameters, overrides, prompt, ...outputSettings, totalCount: totalCount ?? recordedTotal, ...delivery(requested) };
    if (operation === 'image_generation') return { operation, ...common };
    if (operation !== 'image_edit') return null;
    const references = Array.isArray(requested['references']) ? requested['references'].map(reference) : [];
    if (references.some((entry) => entry === null)) return null;
    return { operation, ...common, references: references.filter((entry): entry is StudioInputReference => entry !== null), mask: reference(requested['mask']), ...(sourceOutput === null ? {} : { sourceOutput }) };
};

const retryImageRequests = (request: StudioImageRequest, totalCount: number, missingIndices: readonly number[] | null): StudioImageRequest[] => {
    if (request.operation === 'image_upscale') return [request];
    const replay = { ...request, totalCount };
    delete replay.translation;
    const requestedSeed = request.parameters['image_seed'];
    if (missingIndices === null || requestedSeed === undefined) return [replay];
    const seed = typeof requestedSeed === 'number' && Number.isSafeInteger(requestedSeed) ? String(requestedSeed) : requestedSeed;
    if (typeof seed !== 'string' || !isStudioSeedText(seed)) throw new TypeError('Studio could not recover the original image seed.');
    const requests: StudioImageRequest[] = [];
    let start = missingIndices[0];
    if (start === undefined) return requests;
    let previous = start;
    const append = (first: number, last: number): void => {
        const firstSeed = String(BigInt(seed) + BigInt(first));
        const lastSeed = String(BigInt(seed) + BigInt(last));
        if (!isStudioSeedText(lastSeed)) throw new TypeError('Studio could not recover the missing seed range.');
        requests.push({ ...replay, totalCount: last - first + 1, parameters: { ...replay.parameters, 'image_seed': firstSeed } });
    };
    for (const index of missingIndices.slice(1)) {
        if (index !== previous + 1) {
            append(start, previous);
            start = index;
        }
        previous = index;
    }
    append(start, previous);
    return requests;
};

export { replayRequest, retryImageRequests };
