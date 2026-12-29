#!/usr/bin/env node
/* SoAI - Frontend static icon and hero icon registry generator [frontend/scripts/generateIconRegistry.mts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import prettier from 'prettier';
import { normalizeSvgMarkup } from '../assets/ts/core/ui/icons/iconMarkup.ts';

const projectRoot = path.resolve(fileURLToPath(new URL('..', import.meta.url)));
const iconsDir = path.join(projectRoot, 'assets', 'img', 'icons');
const heroIconsDir = path.join(iconsDir, 'hero');
const registryDir = path.join(projectRoot, 'assets', 'ts', 'core', 'ui', 'icons');
const iconOutputPath = path.join(registryDir, 'iconRegistry.generated.ts');
const heroIconOutputPath = path.join(registryDir, 'heroIconRegistry.generated.ts');
const svgExtensionPattern = /\.svg$/iu;
const dataUriReservedCharacterPattern = /[\r\n%#<>?[\\\]^`{|}]/gu;
const licenseLine = '// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0';

const readSvgFileNames = (directory: string): readonly string[] =>
    fs
        .readdirSync(directory, { withFileTypes: true })
        .filter((entry): entry is fs.Dirent => entry.isFile() && entry.name.endsWith('.svg'))
        .map((entry) => entry.name)
        .sort((a, b) => a.localeCompare(b));

const readSvgMarkup = (directory: string, fileName: string): string => normalizeSvgMarkup(fs.readFileSync(path.join(directory, fileName), 'utf8'));

const toRegistryName = (fileName: string): string => fileName.replace(svgExtensionPattern, '');

const toSvgDataUri = (fileName: string, svgMarkup: string): string => {
    if (svgMarkup.includes("'") || /[^\x20-\x7e\r\n\t]/u.test(svgMarkup)) {
        throw new Error(`Hero icon ${fileName} must contain only printable ASCII without apostrophes`);
    }
    const singleQuoted = svgMarkup.replace(/"/gu, "'");
    return `data:image/svg+xml,${singleQuoted.replace(dataUriReservedCharacterPattern, (character) => encodeURIComponent(character))}`;
};

const buildIconFile = (fileNames: readonly string[]): string => {
    const header = '/* SoAI - Frontend core ui generated icon registry definitions [frontend/assets/ts/core/ui/icons/iconRegistry.generated.ts] */';
    const entries = fileNames.map((fileName) => `    ${JSON.stringify(toRegistryName(fileName))}: ${JSON.stringify(readSvgMarkup(iconsDir, fileName))},`);
    const lines: string[] = [header, licenseLine, '', 'export const STATIC_ICON_REGISTRY: Readonly<Record<string, string>> = {', ...entries, '};', 'export type IconName = keyof typeof STATIC_ICON_REGISTRY;'];
    return `${lines.join('\n')}\n`;
};

const buildHeroIconFile = (fileNames: readonly string[]): string => {
    const header = '/* SoAI - Frontend core ui generated hero icon registry definitions [frontend/assets/ts/core/ui/icons/heroIconRegistry.generated.ts] */';
    const names = fileNames.map(toRegistryName);
    const entries = fileNames.map((fileName) => `    ${JSON.stringify(toRegistryName(fileName))}: ${JSON.stringify(toSvgDataUri(fileName, readSvgMarkup(heroIconsDir, fileName)))},`);
    const lines: string[] = [header, licenseLine, '', `export type HeroIconName = ${names.map((name) => JSON.stringify(name)).join(' | ')};`, '', 'export const HERO_ICON_SOURCES: Readonly<Record<HeroIconName, string>> = {', ...entries, '};'];
    return `${lines.join('\n')}\n`;
};

const writeFormattedFile = async (outputPath: string, source: string): Promise<void> => {
    const config = await prettier.resolveConfig(outputPath);
    const formattedSource = await prettier.format(source, {
        ...(config ?? {}),
        filepath: outputPath
    });
    fs.writeFileSync(outputPath, formattedSource, 'utf8');
};

const main = async (): Promise<void> => {
    await writeFormattedFile(iconOutputPath, buildIconFile(readSvgFileNames(iconsDir)));
    await writeFormattedFile(heroIconOutputPath, buildHeroIconFile(readSvgFileNames(heroIconsDir)));
};

const isDirectExecution = (): boolean => {
    const entryPath = process.argv[1];
    if (!entryPath) {
        return false;
    }
    return path.resolve(entryPath) === fileURLToPath(import.meta.url);
};

if (isDirectExecution()) {
    void main();
}
