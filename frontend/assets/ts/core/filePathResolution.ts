/* SoAI - Shared frontend file path resolution [frontend/assets/ts/core/filePathResolution.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { toTrimmedString } from '@core/normalize.ts';

const isAbsoluteFilesystemPath = (value: string): boolean => {
    const normalizedValue = value.trim();
    return /^[a-zA-Z]:[\\/]/.test(normalizedValue) || normalizedValue.startsWith('/') || normalizedValue.startsWith('\\\\') || normalizedValue.startsWith('//');
};

const resolveAbsoluteFilesystemPath = <TBasePath, TPath>(basePath: TBasePath, path: TPath): string => {
    const normalizedBasePath = toTrimmedString(basePath);
    const normalizedPath = toTrimmedString(path);

    if (!normalizedPath) {
        return normalizedBasePath;
    }
    if (isAbsoluteFilesystemPath(normalizedPath)) {
        return normalizedPath;
    }
    if (!normalizedBasePath) {
        return normalizedPath;
    }

    const trimmedBasePath = normalizedBasePath.replace(/[\\/]+$/, '');
    const trimmedPath = normalizedPath.replace(/^[\\/]+/, '');
    const separator = trimmedBasePath.includes('\\') && !trimmedBasePath.includes('/') ? '\\' : '/';
    return `${trimmedBasePath}${separator}${trimmedPath}`;
};

const normalizePathLeafSource = <T>(value: T): string => {
    const trimmed = toTrimmedString(value);
    return trimmed.replace(/\\/g, '/');
};

const normalizeUrlPathLeafSource = <T>(value: T): string => {
    const trimmed = toTrimmedString(value);
    const withoutQuery = trimmed.split('?', 1)[0] ?? '';
    return withoutQuery.split('#', 1)[0]?.replace(/\\/g, '/') ?? '';
};

const resolvePathLeaf = <T>(value: T): string => {
    const normalized = normalizePathLeafSource(value);
    if (!normalized) {
        return '';
    }
    const segments = normalized.split('/').filter((segment) => segment.trim().length > 0);
    return segments.length > 0 ? (segments[segments.length - 1] ?? '').trim() : '';
};

const resolveUrlPathLeaf = <T>(value: T): string => {
    const normalized = normalizeUrlPathLeafSource(value);
    if (!normalized) {
        return '';
    }
    const segments = normalized.split('/').filter((segment) => segment.trim().length > 0);
    return segments.length > 0 ? (segments[segments.length - 1] ?? '').trim() : '';
};

const resolveLeafExtension = (leaf: string): string | null => {
    if (!leaf) {
        return null;
    }
    const dotIndex = leaf.lastIndexOf('.');
    if (dotIndex < 0 || dotIndex >= leaf.length - 1) {
        return null;
    }
    const extension = leaf.slice(dotIndex + 1).trim();
    return extension || null;
};

const resolvePathExtension = <T>(value: T): string | null => resolveLeafExtension(resolvePathLeaf(value));

const resolveUrlPathExtension = <T>(value: T): string | null => {
    return resolveLeafExtension(resolveUrlPathLeaf(value));
};

export { resolvePathExtension, isAbsoluteFilesystemPath, resolveAbsoluteFilesystemPath, resolvePathLeaf, resolveUrlPathExtension };
