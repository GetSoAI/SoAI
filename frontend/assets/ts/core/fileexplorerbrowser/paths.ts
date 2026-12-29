/* SoAI - Shared file explorer browser paths [frontend/assets/ts/core/fileexplorerbrowser/paths.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isAbsoluteFilesystemPath } from '@core/filePathResolution.ts';

const toVirtualPath = (value: string): string => {
    const withRoot = value.startsWith('/') ? value : `/${value}`;
    const collapsed = withRoot.replace(/\/{2,}/g, '/');
    if (collapsed === '') {
        return '/';
    }
    return collapsed.length > 1 && collapsed.endsWith('/') ? collapsed.slice(0, -1) : collapsed;
};

const joinVirtualPath = (parentPath: string, childName: string): string => {
    const base = toVirtualPath(parentPath);
    return toVirtualPath(base === '/' ? `/${childName}` : `${base}/${childName}`);
};

const parentVirtualPath = (path: string): string => {
    const normalized = toVirtualPath(path);
    if (normalized === '/') {
        return '/';
    }
    const parts = normalized.split('/').filter(Boolean);
    parts.pop();
    return parts.length > 0 ? `/${parts.join('/')}` : '/';
};

const basenameVirtualPath = (path: string): string => {
    const normalized = toVirtualPath(path);
    if (normalized === '/') {
        return '/';
    }
    const parts = normalized.split('/').filter(Boolean);
    return parts[parts.length - 1] ?? '/';
};

const isWindowsLikePath = (value: string): boolean => {
    const trimmed = value.trim();
    if (!trimmed) {
        return false;
    }
    if (trimmed.includes('\\')) {
        return true;
    }
    if (/^[A-Za-z]:/.test(trimmed)) {
        return true;
    }
    return trimmed.startsWith('//');
};

const normalizeOsPathForComparison = (value: string): string => {
    if (!value) {
        return '';
    }
    const replaced = value.replace(/\\/g, '/');
    if (replaced.startsWith('//')) {
        const rest = replaced.slice(2).replace(/\/{2,}/g, '/');
        return `//${rest}`;
    }
    return replaced.replace(/\/{2,}/g, '/');
};

const stripTrailingForwardSlashes = (value: string): string => {
    if (value === '/' || value === '') {
        return value;
    }
    if (/^[A-Za-z]:\/?$/.test(value)) {
        return value;
    }
    return value.replace(/\/+$/g, '');
};

const stripTrailingSeparator = (value: string, separator: '\\' | '/'): string => {
    if (!value) {
        return value;
    }
    if (separator === '/') {
        return stripTrailingForwardSlashes(value);
    }
    if (value === '\\\\') {
        return value;
    }
    if (/^[A-Za-z]:\\\\$/.test(value)) {
        return value.slice(0, 2);
    }
    return value.replace(/\\+$/g, '');
};

const resolveAbsolutePath = (rootPathResolved: string | null, virtualPath: string): string | null => {
    if (!rootPathResolved) {
        return null;
    }
    const normalizedVirtual = toVirtualPath(virtualPath);
    if (rootPathResolved === '/' && normalizedVirtual.startsWith('/')) {
        return normalizedVirtual;
    }
    if (normalizedVirtual === '/') {
        return rootPathResolved;
    }
    const separator: '\\' | '/' = isWindowsLikePath(rootPathResolved) ? '\\' : '/';
    const rootBase = stripTrailingSeparator(rootPathResolved, separator);
    const remainder = normalizedVirtual.slice(1).replace(/\//g, separator);
    return `${rootBase}${separator}${remainder}`;
};

const resolveVirtualPathFromAbsolute = (rootPathResolved: string, absolutePath: string): string | null => {
    if (!absolutePath || !isAbsoluteFilesystemPath(absolutePath)) {
        return null;
    }
    const rootComparable = normalizeOsPathForComparison(rootPathResolved);
    const absoluteComparable = normalizeOsPathForComparison(absolutePath);
    if (!rootComparable) {
        return null;
    }
    const windowsLike = isWindowsLikePath(rootPathResolved);
    const compareRoot = windowsLike ? rootComparable.toLowerCase() : rootComparable;
    const compareAbs = windowsLike ? absoluteComparable.toLowerCase() : absoluteComparable;
    if (compareRoot === '/') {
        return compareAbs.startsWith('/') ? toVirtualPath(absoluteComparable) : null;
    }
    const rootNoTrailing = stripTrailingForwardSlashes(compareRoot);
    if (compareAbs === rootNoTrailing) {
        return '/';
    }
    const prefix = rootNoTrailing.endsWith('/') ? rootNoTrailing : `${rootNoTrailing}/`;
    if (!compareAbs.startsWith(prefix)) {
        return null;
    }
    return toVirtualPath(absoluteComparable.slice(prefix.length));
};

const normalizeVirtualPathSegments = (path: string): string | null => {
    const segments: string[] = [];
    for (const segment of toVirtualPath(path).split('/')) {
        if (segment === '' || segment === '.') continue;
        if (segment !== '..') segments.push(segment);
        else if (segments.pop() === undefined) return null;
    }
    return `/${segments.join('/')}`;
};

const isSameFilesystemLocation = (first: string, second: string): boolean => resolveVirtualPathFromAbsolute(first, second) === '/';

const resolveFileBrowserEnteredPath = (rootPathResolved: string | null, enteredPath: string): string | null => {
    const trimmedPath = enteredPath.trim();
    if (!trimmedPath) {
        return null;
    }
    if (rootPathResolved) {
        const virtualPath = resolveVirtualPathFromAbsolute(rootPathResolved, trimmedPath);
        if (virtualPath !== null) {
            return virtualPath;
        }
        if (isWindowsLikePath(trimmedPath)) {
            return null;
        }
    }
    return toVirtualPath(trimmedPath);
};

export { basenameVirtualPath, isSameFilesystemLocation, joinVirtualPath, normalizeVirtualPathSegments, parentVirtualPath, resolveAbsolutePath, resolveFileBrowserEnteredPath, resolveVirtualPathFromAbsolute, toVirtualPath };
type FileExplorerRenameLeafError = 'invalid' | 'pathSeparator' | 'required' | 'unchanged';

const FORBIDDEN_RENAME_LEAF_CHARACTERS: readonly string[] = [':', '*', '?', '"', '<', '>', '|'];
const RESERVED_WINDOWS_RENAME_LEAF_PATTERN = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?$/i;

const normalizeFileExplorerRenameLeaf = (value: string): string => value.trim();

const validateFileExplorerRenameLeaf = (value: string, currentLeaf: string): FileExplorerRenameLeafError | null => {
    const normalized = normalizeFileExplorerRenameLeaf(value);
    if (!normalized) {
        return 'required';
    }
    if (value === currentLeaf || normalized === currentLeaf) {
        return 'unchanged';
    }
    if (normalized.includes('/') || normalized.includes('\\')) {
        return 'pathSeparator';
    }
    if (normalized.includes('\x00') || normalized === '.' || normalized === '..') {
        return 'invalid';
    }
    if (normalized.endsWith('.') || RESERVED_WINDOWS_RENAME_LEAF_PATTERN.test(normalized)) {
        return 'invalid';
    }
    if (FORBIDDEN_RENAME_LEAF_CHARACTERS.some((character) => normalized.includes(character))) {
        return 'invalid';
    }
    return null;
};

export { normalizeFileExplorerRenameLeaf, validateFileExplorerRenameLeaf };
export type { FileExplorerRenameLeafError };

const encodeVirtualPathAttribute = (path: string): string => (path.startsWith('/') && (path.trimEnd() !== path || /[\r\n\t]/u.test(path)) ? encodeURIComponent(path) : path);
const decodeVirtualPathAttribute = (value: string): string => (value.startsWith('%2F') ? decodeURIComponent(value) : value);
export { encodeVirtualPathAttribute, decodeVirtualPathAttribute };
