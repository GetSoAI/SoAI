/* SoAI - Interface font preference domain [frontend/assets/ts/core/theme/interfaceFont.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { JsonValue } from '@core/types/jsonValues.ts';

type InterfaceFontId = 'soai-sans' | 'system-ui' | 'atkinson-hyperlegible-next' | 'fraunces' | 'jetbrains-mono';

const INTERFACE_FONT_IDS: readonly InterfaceFontId[] = Object.freeze(['soai-sans', 'system-ui', 'atkinson-hyperlegible-next', 'fraunces', 'jetbrains-mono']);
const DEFAULT_INTERFACE_FONT: InterfaceFontId = 'soai-sans';
const INTERFACE_FONT_ATTRIBUTE = 'data-interface-font';
const INTERFACE_FONT_STORAGE_KEY = 'soai.ui.interface_font';

const isInterfaceFontId = (value: JsonValue | null | undefined): value is InterfaceFontId => INTERFACE_FONT_IDS.some((id) => id === value);

const applyInterfaceFontAttribute = (root: Element, font: InterfaceFontId, writeAttribute: (name: string, value: string) => void): boolean => {
    if (!isInterfaceFontId(font)) {
        throw new TypeError('Interface font must be one of the supported font identifiers');
    }
    const previousFont = root.getAttribute(INTERFACE_FONT_ATTRIBUTE);
    writeAttribute(INTERFACE_FONT_ATTRIBUTE, font);
    return previousFont !== font;
};

export { DEFAULT_INTERFACE_FONT, INTERFACE_FONT_ATTRIBUTE, INTERFACE_FONT_IDS, INTERFACE_FONT_STORAGE_KEY, applyInterfaceFontAttribute, isInterfaceFontId };
export type { InterfaceFontId };
