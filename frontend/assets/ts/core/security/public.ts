/* SoAI - Frontend security API public surface [frontend/assets/ts/core/security/public.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export { isAbsoluteHttpUrl, isTrustedHtml, renderLabelAttributes, resolveHttpUrl, resolveHttpsWebsiteUrl, securityApi, toTrustedHtml, toTrustedSvg, toTrustedTableBodyHtml, toTrustedUiHtml } from '@core/security/securityApi.ts';
export type { SecurityAPI, TrustedHtml } from '@core/security/securityApi.ts';
export { createSvgImageSource, MAX_SVG_IMAGE_ELEMENTS } from '@core/security/svgMarkupSanitizer.ts';
