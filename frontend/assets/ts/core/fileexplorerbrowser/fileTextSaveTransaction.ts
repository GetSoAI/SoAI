/* SoAI - Existing file text save and rename transaction [frontend/assets/ts/core/fileexplorerbrowser/fileTextSaveTransaction.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { APIError, isNetworkError } from '@core/apiError.ts';
import type { ContentPreviewTextDraftSnapshot } from '@core/ui/modals/contentpreview/types.ts';
import { basenameVirtualPath, joinVirtualPath, parentVirtualPath, validateFileExplorerRenameLeaf } from '@core/fileexplorerbrowser/paths.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';

type FileTextSaveDraft = ContentPreviewTextDraftSnapshot & Readonly<{ editorContent: string; sha256: string }>;

interface ExistingFileTextSaveTransactionRequest {
    readSource: (path: string) => Promise<{ path: string; sha256: string | null }>;
    expectedSha256: string;
    sourcePath: string;
    destinationPath: string;
    content: string;
    sha256: string;
    writeFile: (path: string, content: string, expectedSha256: string) => Promise<void>;
    movePath: (sourcePath: string, destinationPath: string, expectedSha256: string) => Promise<void>;
}

interface ExistingFileTextSaveTransactionOutcome {
    committedPath: string;
    renameError: Error | null;
}

const uncertain = (error: Error): boolean => isNetworkError(error) || (error instanceof APIError && (error.status === 408 || error.status >= 500 || error.code === 'file_publication_uncertain'));

type WrittenContentProbe = Pick<ExistingFileTextSaveTransactionRequest, 'readSource' | 'sha256'>;

const matchesWrittenContent = async (request: WrittenContentProbe, path: string): Promise<boolean> => {
    const current = await request.readSource(path);
    return current.path === path && current.sha256 === request.sha256;
};

const confirmFileTextWrite = async (request: WrittenContentProbe, path: string, write: () => Promise<void>): Promise<void> => {
    try {
        await write();
    } catch (error) {
        const failure = ensureError(error);
        if (!uncertain(failure) || !(await matchesWrittenContent(request, path))) throw failure;
    }
};

const commitExistingFileTextSaveTransaction = async (request: ExistingFileTextSaveTransactionRequest): Promise<ExistingFileTextSaveTransactionOutcome> => {
    const committedSha256 = request.sha256;
    const changed = committedSha256 !== request.expectedSha256;
    if (changed) {
        await confirmFileTextWrite(request, request.sourcePath, async () => {
            await request.writeFile(request.sourcePath, request.content, request.expectedSha256);
        });
    }
    if (request.destinationPath === request.sourcePath) {
        return { committedPath: request.sourcePath, renameError: null };
    }
    try {
        await request.movePath(request.sourcePath, request.destinationPath, committedSha256);
        return { committedPath: request.destinationPath, renameError: null };
    } catch (error) {
        const renameError = ensureError(error);
        if (uncertain(renameError)) {
            try {
                if (!(await matchesWrittenContent(request, request.sourcePath))) throw renameError;
            } catch (probeError) {
                if (!(probeError instanceof APIError && probeError.status === 404)) throw ensureError(probeError);
                if (await matchesWrittenContent(request, request.destinationPath)) return { committedPath: request.destinationPath, renameError: null };
                throw renameError;
            }
        }
        if (!changed) throw renameError;
        errorHandler.warn('FileTextSaveTransaction', 'File rename failed after the content write committed', renameError);
        return { committedPath: request.sourcePath, renameError };
    }
};

const resolveFileTextDestination = (path: string, title: string): string => {
    const leaf = basenameVirtualPath(path);
    if (title === leaf) return path;
    if (validateFileExplorerRenameLeaf(title, leaf) !== null) throw new Error('Invalid preview filename');
    return joinVirtualPath(parentVirtualPath(path), title);
};

const fileTextRepresentation = (content: string) => {
    const separators = content.match(/\r\n|\r|\n/gu) ?? [];
    const editor = content.replace(/\r\n?/gu, '\n');
    const counts = new Map<string, number>();
    for (const separator of separators) counts.set(separator, (counts.get(separator) ?? 0) + 1);
    const predominant = [...counts].sort((first, second) => second[1] - first[1])[0]?.[0] ?? '\n';
    return {
        editor,
        serialize: async (value: string, confirm: (ending: string) => Promise<boolean>): Promise<string | null> => {
            if (value === editor) return content;
            if (counts.size < 2) return predominant === '\n' ? value : value.replaceAll('\n', predominant);
            const lines = value.split('\n');
            if (lines.length === separators.length + 1) return lines.map((line, index) => line + (separators[index] ?? '')).join('');
            const ending = predominant === '\r\n' ? 'CRLF' : predominant === '\r' ? 'CR' : 'LF';
            return (await confirm(ending)) ? lines.join(predominant) : null;
        }
    };
};
export { commitExistingFileTextSaveTransaction, confirmFileTextWrite, resolveFileTextDestination, fileTextRepresentation };
export type { FileTextSaveDraft, ExistingFileTextSaveTransactionOutcome, ExistingFileTextSaveTransactionRequest };
