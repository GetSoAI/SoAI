/* SoAI - Decoded realtime model collection contract [frontend/assets/ts/core/models/decodedModelCollection.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeImageModelSupport } from '@core/api/contracts/imageModelContracts.ts';
import { resolveModelSelectionId } from '@core/models/modelIdentity.ts';
import { isObject, isString } from '@core/typeGuards.ts';
import type { ModelData } from '@core/types/modelTypes.ts';
import { isJsonArray, type JsonValue } from '@core/types/jsonValues.ts';

const decodeModel = (value: JsonValue): ModelData | null => {
    if (!isObject(value)) {
        return null;
    }
    const id = value['id'];
    const name = value['name'];
    if (!isString(id) || id.trim().length === 0 || !isString(name) || name.trim().length === 0) {
        return null;
    }
    const imageSupport = decodeImageModelSupport(value);
    return imageSupport === undefined ? { ...value, id, name } : { ...value, id, name, imageSupport };
};

const readDecodedModelCollection = (payload: JsonValue): ModelData[] | null => {
    if (!isJsonArray(payload)) {
        return null;
    }
    const models: ModelData[] = [];
    const identities = new Set<string>();
    for (const entry of payload) {
        const model = decodeModel(entry);
        if (model === null) {
            return null;
        }
        const identity = resolveModelSelectionId(model);
        if (identities.has(identity)) return null;
        identities.add(identity);
        models.push(model);
    }
    return models;
};

export { readDecodedModelCollection };
