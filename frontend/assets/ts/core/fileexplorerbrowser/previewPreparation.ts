/* SoAI - Shared file browser preview preparation [frontend/assets/ts/core/fileexplorerbrowser/previewPreparation.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { extractErrorCode, ensureError } from '@core/errors/coerce.ts';
import { type FileTextSaveDraft, fileTextRepresentation } from '@core/fileexplorerbrowser/fileTextSaveTransaction.ts';
import { validateFileExplorerRenameLeaf, basenameVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';
import { i18n } from '@core/i18n/index.ts';
import { sha256Hex } from '@core/security/sha256.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { throwIfAborted } from '@core/errors/abort.ts';
import { classifyFileBrowserMimeType } from '@core/fileexplorerbrowser/mediaClassification.ts';
import type { FileBrowserMediaType, FileBrowserMetadata, FileBrowserReadPayload } from '@core/fileexplorerbrowser/types.ts';
import { normalizeMimeType } from '@core/media/mimeTypes.ts';
import { describeTextPreview, resolveFileExplorerPreviewHeaderDescription } from '@core/ui/modals/contentpreview/headerDescriptions.ts';
import { createTextContentPreviewRequest } from '@core/ui/modals/contentpreview/requestFactories.ts';
import type { ContentPreviewSourceReference, ContentPreviewTextRequest, ContentPreviewTextSaveResult } from '@core/ui/modals/contentpreview/types.ts';

interface FilePreviewMetadata {
    metadata: FileBrowserMetadata;
    type: FileBrowserMediaType;
    headerDescription: string;
    sourceReference: ContentPreviewSourceReference;
}

const prepareFilePreview = async (path: string, signal: AbortSignal, loadMetadata: (path: string, signal: AbortSignal) => Promise<FileBrowserMetadata>, surface: 'explorer' | 'search'): Promise<FilePreviewMetadata | null> => {
    const metadata = await loadMetadata(path, signal);
    throwIfAborted(signal);
    if (metadata.path !== path) throw new Error('Unexpected metadata path');
    if (metadata.isDirectory) return null;
    const mimeType = normalizeMimeType(metadata.mimeType);
    const type = surface === 'explorer' && mimeType === 'image/svg+xml' ? 'image' : classifyFileBrowserMimeType(mimeType);
    return { metadata, type, headerDescription: resolveFileExplorerPreviewHeaderDescription(metadata), sourceReference: { type: 'path', value: metadata.path } };
};

const readFileTextPreview = async (metadata: FileBrowserMetadata, owner: PresentationOwner, signal: AbortSignal, read: (encoding?: 'windows-1252') => Promise<FileBrowserReadPayload>): Promise<FileBrowserReadPayload | null> => {
    let result: FileBrowserReadPayload;
    try {
        result = await read();
    } catch (error) {
        throwIfAborted(signal);
        const code = extractErrorCode(error);
        if (code === 'binary_file_content') return null;
        if (code !== 'ambiguous_text_encoding') throw ensureError(error);
        if (!(await requireDialogsService().showConfirmation({ owner, signal, message: i18n.t('fileExplorer.errors.ambiguousEncoding') }))) return null;
        throwIfAborted(signal);
        result = await read('windows-1252');
    }
    throwIfAborted(signal);
    if (result.path !== metadata.path || result.sizeBytes !== metadata.size) throw new Error('File changed during preview');
    return result;
};

type FileTextPreviewOptions = Omit<Parameters<typeof createTextContentPreviewRequest>[0], 'onRequestSave' | 'scope' | 'type' | 'baseline' | 'editable' | 'languageMode' | 'disableCopyWhenEmpty' | 'disableDownloadWhenEmpty' | 'colorToolkit' | 'sourceReference' | 'enhance'> & { onRequestSave: (draft: FileTextSaveDraft, expectedSha256: string | null) => Promise<ContentPreviewTextSaveResult | null> };

const createFileTextPreview = (path: string, preview: FileBrowserReadPayload | null, options: FileTextPreviewOptions, configuration = false): ContentPreviewTextRequest => {
    let representation = fileTextRepresentation(preview?.content ?? '');
    let expected = preview?.sha256 ?? null;
    let currentPath = path;
    const bom = preview?.encoding === 'utf-8-sig' ? '\uFEFF' : '';
    return createTextContentPreviewRequest({
        ...options,
        scope: 'fileExplorer',
        type: 'text',
        baseline: { title: basenameVirtualPath(path), content: representation.editor, promptColor: null, sourceBytes: preview?.sizeBytes },
        editable: preview?.editable ?? true,
        validateDraft: (draft) => draft.title === basenameVirtualPath(currentPath) || validateFileExplorerRenameLeaf(draft.title, basenameVirtualPath(currentPath)) === null,
        onRequestSave:
            preview && !preview.editable
                ? null
                : async (draft) => {
                      const serialized = await representation.serialize(draft.content, async (ending) => await requireDialogsService().showConfirmation({ owner: options.owner, message: i18n.t('fileExplorer.errors.mixedEndings', { ending }), confirmText: i18n.t('common.save') }));
                      if (serialized === null) return null;
                      const content = bom + serialized;
                      const unchanged = draft.content === representation.editor;
                      const bytes = new TextEncoder().encode(content);
                      const sha256 = unchanged && expected ? expected : sha256Hex(bytes);
                      const result = await options.onRequestSave({ ...draft, content, editorContent: draft.content, sha256 }, expected);
                      if (!result) return null;
                      currentPath = result.sourceReference?.value ?? currentPath;
                      expected = sha256;
                      if (!unchanged) representation = fileTextRepresentation(serialized);
                      return { ...result, headerDescription: describeTextPreview(result.headerDescription ?? options.headerDescription, preview?.encoding ?? 'utf-8', false, true), baseline: { ...result.baseline, content: representation.editor, sourceBytes: bytes.length } };
                  },
        headerDescription: preview ? describeTextPreview(options.headerDescription, preview.encoding, preview.truncated, preview.editable) : options.headerDescription,
        plaintext: configuration || preview?.truncated === true || (preview !== null && !preview.encoding.startsWith('utf-')),
        languageMode: 'default',
        disableCopyWhenEmpty: false,
        disableDownloadWhenEmpty: false,
        colorToolkit: null,
        sourceReference: { type: 'path', value: path },
        enhance: null
    });
};
export { createFileTextPreview, prepareFilePreview, readFileTextPreview };
