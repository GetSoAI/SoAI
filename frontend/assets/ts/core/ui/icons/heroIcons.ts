/* SoAI - Shared UI hero icon rendering [frontend/assets/ts/core/ui/icons/heroIcons.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { TrustedHtml } from '@core/security/public.ts';
import { EMPTY_UI_HTML, uiAttr, uiHtml } from '@core/security/uiHtml.ts';
import { HERO_ICON_SOURCES, type HeroIconName } from '@core/ui/icons/heroIconRegistry.generated.ts';

type ModalHeroIconName = Extract<HeroIconName, `modal-${string}`>;
type OverlayHeroIconName = Extract<HeroIconName, `overlay-${string}`>;
type FileHeroIconName = Extract<HeroIconName, `file-${string}` | 'folder'>;

const MODAL_HERO_ICON_SIZE = 86;
const OVERLAY_HERO_ICON_SIZE = 108;
const FILE_HERO_ICON_SIZE = 48;

const MIRRORED_HERO_ICONS: ReadonlySet<HeroIconName> = new Set<HeroIconName>(['modal-external-link']);

const renderHeroIcon = (name: HeroIconName, size: number): TrustedHtml => {
    const mirrorAttribute = MIRRORED_HERO_ICONS.has(name) ? uiHtml` data-icon-mirror="true"` : EMPTY_UI_HTML;
    return uiHtml`<img class="ui-hero-icon" src="${uiAttr(HERO_ICON_SOURCES[name])}" width="${uiAttr(size)}" height="${uiAttr(size)}" alt="" aria-hidden="true" draggable="false" loading="eager" decoding="async" data-hero-icon-name="${uiAttr(name)}"${mirrorAttribute}>`;
};

const renderModalHeroIcon = (name: ModalHeroIconName): TrustedHtml => renderHeroIcon(name, MODAL_HERO_ICON_SIZE);

const renderOverlayHeroIcon = (name: OverlayHeroIconName): TrustedHtml => renderHeroIcon(name, OVERLAY_HERO_ICON_SIZE);

const renderFileHeroIcon = (name: FileHeroIconName): TrustedHtml => renderHeroIcon(name, FILE_HERO_ICON_SIZE);

export { renderFileHeroIcon, renderModalHeroIcon, renderOverlayHeroIcon };
export type { FileHeroIconName, ModalHeroIconName, OverlayHeroIconName };
