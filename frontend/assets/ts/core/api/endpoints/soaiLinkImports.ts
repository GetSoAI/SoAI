/* SoAI - Conversation file-link preparation [frontend/assets/ts/core/api/endpoints/soaiLinkImports.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError } from '@core/apiError.ts';
import type { ApiClientContext } from '@core/api/types/apiClientContext.ts';
import type { RequestOptions } from '@core/api/types/request.ts';
import { decodeSoaiLinkResolve, decodeSoaiToken, type SoaiLinkResolveRequest, type SoaiLinkResolveResponse } from '@core/api/contracts/webuiChatOperationContracts.ts';
import { serializeSoaiLinkResolveRequest } from '@core/api/contracts/webuiSoaiPathSerialization.ts';
import { buildSoaiPathToken, extractSoaiPathTokenTexts } from '@core/soailinks/codec.ts';
import { throwIfAborted } from '@core/errors/abort.ts';

const resolveSoaiLinksWithImports = async (api: ApiClientContext, endpoint: string, conversationId: string, payload: SoaiLinkResolveRequest, options: RequestOptions): Promise<SoaiLinkResolveResponse> => {
    try {
        return decodeSoaiLinkResolve(await api.post(endpoint, serializeSoaiLinkResolveRequest(payload), options));
    } catch (error) {
        if (!(error instanceof APIError) || error.code !== 'soai_link_import_required') throw error;
    }
    const tokens = extractSoaiPathTokenTexts(payload.rawText);
    const prepared: string[] = [];
    const importedPaths = new Map<string, string>();
    for (const token of tokens) {
        throwIfAborted(options.signal);
        const imported = importedPaths.get(token.virtualPath);
        if (imported !== undefined) {
            prepared.push(buildSoaiPathToken({ virtualPath: imported, label: token.label }));
            continue;
        }
        const result = decodeSoaiToken(await api.post(`/api/v1/webui/conversations/${api.encodePathSegment(conversationId)}/soai-links/import`, { token: token.token }, options));
        if (result.state !== 'available') throw new Error('The shared file is unavailable');
        const importedTokens = extractSoaiPathTokenTexts(result.token);
        const importedToken = importedTokens[0];
        if (importedTokens.length !== 1 || importedToken === undefined || importedToken.token !== result.token) throw new Error('Imported file-link identity is missing');
        importedPaths.set(token.virtualPath, importedToken.virtualPath);
        prepared.push(result.token);
    }
    throwIfAborted(options.signal);
    let rawText = '';
    let cursor = 0;
    for (const [index, token] of tokens.entries()) {
        const importedToken = prepared[index];
        if (importedToken === undefined) throw new Error('Imported file-link identity is missing');
        rawText += payload.rawText.slice(cursor, token.startIndex) + importedToken;
        cursor = token.endIndex;
    }
    rawText += payload.rawText.slice(cursor);
    const response = decodeSoaiLinkResolve(await api.post(endpoint, serializeSoaiLinkResolveRequest({ rawText }), options));
    if (response.records.length !== tokens.length || response.tokenCount !== tokens.length) throw new Error('Imported file-link count changed');
    return {
        ...response,
        records: response.records.map((record, index) => {
            const original = tokens[index];
            if (original === undefined || record.token !== prepared[index]) throw new Error('Imported file-link identity changed');
            return { ...record, token: original.token };
        })
    };
};

export { resolveSoaiLinksWithImports };
