/* SoAI - Build-time startup translation extraction [frontend/build/bootMessages.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { readFileSync } from 'node:fs';
import path from 'node:path';
import { BOOT_MESSAGE_KEYS, LAUNCHER_SPLASH_MESSAGE_KEYS, PRELOADER_MESSAGE_KEYS, type BootMessageCatalog } from '../assets/ts/core/languageservice/bootMessageCatalog.ts';
import { isObject, normalizeTranslations, type JsonValue } from '../scripts/translationKeyCatalog.mts';

interface StartupLocale {
    readonly code: string;
    readonly direction: 'ltr' | 'rtl';
    readonly translations: JsonValue;
}

interface StartupTranslations {
    readonly defaultLanguage: string;
    readonly locales: readonly StartupLocale[];
}

const readCatalog = (filename: string): JsonValue => JSON.parse(readFileSync(filename, 'utf8'));

const readStartupTranslations = (frontendRoot: string): StartupTranslations => {
    const directory = path.join(frontendRoot, 'assets/lang');
    const manifest = readCatalog(path.join(directory, 'manifest.json'));
    if (!isObject(manifest) || typeof manifest['defaultLanguage'] !== 'string' || !Array.isArray(manifest['languages'])) throw new Error('Startup translation manifest is invalid');
    const defaultLanguage = manifest['defaultLanguage'];
    const locales = manifest['languages'].map((locale): StartupLocale => {
        if (!isObject(locale) || typeof locale['code'] !== 'string' || (locale['direction'] !== 'ltr' && locale['direction'] !== 'rtl')) throw new Error('Startup translation locale is invalid');
        const code = locale['code'];
        const catalog = readCatalog(path.join(directory, `${code}.json`));
        if (!isObject(catalog) || catalog['translations'] === undefined) throw new Error(`Startup translation catalog is invalid: ${code}`);
        return { code, direction: locale['direction'], translations: normalizeTranslations(catalog['translations']) };
    });
    if (!locales.some((locale) => locale.code === defaultLanguage)) throw new Error('Startup default locale is missing');
    return { defaultLanguage, locales };
};

const extractMessageCatalog = (source: StartupTranslations, keys: readonly string[]): BootMessageCatalog => ({
    defaultLanguage: source.defaultLanguage,
    locales: source.locales.map(({ code, direction, translations }) => {
        const messages: Record<string, string> = {};
        for (const key of keys) {
            let value: JsonValue | undefined = translations;
            for (const segment of key.split('.')) value = value !== undefined && isObject(value) ? value[segment] : undefined;
            if (typeof value !== 'string' || !value.trim()) throw new Error(`Startup translation missing: ${code}:${key}`);
            messages[key] = value;
        }
        return { code, direction, messages };
    })
});

const buildBootMessages = (frontendRoot: string): BootMessageCatalog => extractMessageCatalog(readStartupTranslations(frontendRoot), BOOT_MESSAGE_KEYS);

const buildStartupMessageDefines = (frontendRoot: string): Record<string, string> => {
    const source = readStartupTranslations(frontendRoot);
    return {
        __SOAI_BOOT_MESSAGES__: JSON.stringify(extractMessageCatalog(source, BOOT_MESSAGE_KEYS)),
        __SOAI_PRELOADER_MESSAGES__: JSON.stringify(extractMessageCatalog(source, PRELOADER_MESSAGE_KEYS)),
        __SOAI_LAUNCHER_SPLASH_MESSAGES__: JSON.stringify(extractMessageCatalog(source, LAUNCHER_SPLASH_MESSAGE_KEYS))
    };
};

export { buildBootMessages, buildStartupMessageDefines };
