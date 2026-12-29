/* SoAI - Shared frontend mermaid renderer [frontend/assets/ts/core/mermaidRenderer.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import mermaid from 'mermaid';
import { dom } from '@core/dom/dom.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { securityApi } from '@core/security/public.ts';
import { getCspNonce } from '@core/security/cspNonce.ts';
import { generateSecureId } from '@core/primitives/idGenerator.ts';
import { isHTMLElement, isNonNegativeInteger, isObject } from '@core/typeGuards.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { getErrorReference } from '@core/errors/reference.ts';
import { replaceChildrenFromHtml, replaceChildrenFromTrustedHtml } from '@core/dom/html.ts';
import { decodeBase64Utf8 } from '@core/primitives/base64.ts';
import { i18n } from '@core/i18n/index.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { renderEmptyState } from '@core/ui/emptyState.ts';
import { getIconSync } from '@core/ui/icons/iconservice/public.ts';
import { animatePresenceMorph, measurePresenceSize, prepareEnterWithPresence, stopPresenceAnimation } from '@core/animations/presence/public.ts';

function detectCurrentTheme(): 'dark' | 'default' {
    const root = document.documentElement;
    const isDarkMode = root.classList.contains('theme-dark');
    return isDarkMode ? 'dark' : 'default';
}

function getMermaidFontFamily(): string {
    const body = document.body;
    if (!body) {
        throw new Error('Mermaid rendering requires document.body');
    }
    const fontFamily = getComputedStyle(body).fontFamily.trim();
    if (!fontFamily) {
        throw new Error('Mermaid rendering requires a base font family');
    }
    return fontFamily;
}

function getMermaidFontSize(container: HTMLElement): string {
    const fontSize = getComputedStyle(container).fontSize.trim();
    if (!fontSize) {
        throw new Error('Mermaid rendering requires a computed font size');
    }
    return fontSize;
}

function addNonceToSvgStyles(svgContent: string): string {
    const nonce = getCspNonce();
    if (!nonce) {
        return svgContent;
    }
    const escapedNonce = securityApi.escapeAttribute(nonce);
    return svgContent.replace(/<style([^>]*)>/gi, (styleOpenTag: string, rawAttributes: string): string => {
        const attributes = String(rawAttributes ?? '').replace(/\snonce\s*=\s*(?:"[^"]*"|'[^']*')/gi, '');
        const tagNamePrefix = styleOpenTag.slice(0, '<style'.length);
        return `${tagNamePrefix}${attributes} nonce="${escapedNonce}">`;
    });
}

type MermaidTheme = 'dark' | 'default';

interface MermaidThemeConfig {
    theme: MermaidTheme;
    fontFamily: string;
    fontSize: string;
}

const buildMermaidConfig = (container: HTMLElement): MermaidThemeConfig => ({
    theme: detectCurrentTheme(),
    fontFamily: getMermaidFontFamily(),
    fontSize: getMermaidFontSize(container)
});

const computeMermaidConfigKey = ({ theme, fontFamily, fontSize }: MermaidThemeConfig): string => `${theme}:${fontFamily}:${fontSize}`;

let lastMermaidConfigKey: string | null = null;
const applyMermaidConfig = (config: MermaidThemeConfig): void => {
    const configKey = computeMermaidConfigKey(config);
    if (configKey === lastMermaidConfigKey) {
        return;
    }
    mermaid.initialize({
        startOnLoad: false,
        suppressErrorRendering: true,
        theme: config.theme,
        securityLevel: 'strict',
        htmlLabels: false,
        fontFamily: config.fontFamily,
        themeVariables: {
            fontFamily: config.fontFamily,
            fontSize: config.fontSize
        },
        flowchart: {
            useMaxWidth: true,
            curve: 'basis'
        },
        sequence: {
            useMaxWidth: true,
            wrap: true
        },
        gantt: {
            useMaxWidth: true
        }
    });
    lastMermaidConfigKey = configKey;
};

let renderQueue: Promise<void> = Promise.resolve();
const enqueueMermaidRender = async (task: () => Promise<void>): Promise<void> => {
    renderQueue = renderQueue
        .catch((error) => {
            const runtimeError = ensureError(error);
            errorHandler.warn('MermaidRenderer', 'Mermaid render queue recovered from previous error', runtimeError);
        })
        .then(async () => {
            await task();
        });
    return await renderQueue;
};

const pendingRenders = new WeakMap<HTMLElement, { key: string; token: symbol; promise: Promise<void> }>();
const boundSourceDisclosures = new WeakSet<HTMLDetailsElement>();

function bindMermaidSourceMotion(root: HTMLElement): void {
    for (const source of dom.resolveAll('.mermaid-source', root)) {
        if (!(source instanceof HTMLDetailsElement) || boundSourceDisclosures.has(source)) continue;
        const summary = dom.resolve('summary', source);
        if (!isHTMLElement(summary)) throw new Error('Diagram source requires a summary control');
        source.open = summary.getAttribute('aria-expanded') === 'true';
        summary.addEventListener('click', (event) => {
            event.preventDefault();
            const targetExpanded = summary.getAttribute('aria-expanded') !== 'true';
            const previousSize = measurePresenceSize(source);
            stopPresenceAnimation(source);
            source.open = targetExpanded;
            summary.setAttribute('aria-expanded', String(targetExpanded));
            summary.textContent = targetExpanded ? i18n.t('richText.hideDiagramSource') : i18n.t('richText.diagramSource');
            const targetSize = measurePresenceSize(source);
            if (!targetExpanded) source.open = true;
            const animation = previousSize && targetSize ? animatePresenceMorph(source, previousSize, targetSize, { fadeChildren: false, preserveWrapping: true }) : null;
            if (animation)
                animation.addEventListener(
                    'finish',
                    () => {
                        source.open = targetExpanded;
                    },
                    { once: true }
                );
            else source.open = targetExpanded;
        });
        boundSourceDisclosures.add(source);
    }
}

function renderMermaidFailure(container: HTMLElement, error: Error, definition: string | null): void {
    const hash = 'hash' in error && isObject(error.hash) ? error.hash : null;
    const line = hash && 'line' in hash && isNonNegativeInteger(hash.line) ? hash.line + 1 : null;
    const syntaxFailure = hash !== null || error instanceof SyntaxError;
    const unrecognizedFormat = error.name === 'UnknownDiagramError';
    const reference = getErrorReference(error);
    let message: string;
    if (definition === null) message = i18n.t('richText.errors.diagramSourceUnreadable');
    else if (unrecognizedFormat) message = i18n.t('richText.errors.diagramFormat');
    else if (syntaxFailure) message = line === null ? i18n.t('richText.errors.diagramSyntax') : i18n.t('richText.errors.diagramSyntaxLine', { line: i18n.formatNumber(line) });
    else message = i18n.t('richText.errors.diagramRender');
    if (syntaxFailure || unrecognizedFormat) errorHandler.debug('MermaidRenderer', 'Diagram source rejected', { reference, line });
    else {
        errorHandler.error('MermaidRenderer', 'Diagram rendering failed', { reference, sourceDecoded: definition !== null, errorName: error.name });
        message = `${message} ${i18n.t('app.errors.reference', { reference })}`;
    }
    const source = definition === null ? undefined : uiHtml`<details class="mermaid-source" data-presence-morph><summary class="ui-button ui-button--sm" aria-expanded="false" data-presence-morph>${i18n.t('richText.diagramSource')}</summary><pre dir="ltr" data-code-highlighted="true"><code>${definition}</code></pre></details>`;
    replaceChildrenFromTrustedHtml({
        element: container,
        html: renderEmptyState({
            className: 'mermaid-error',
            iconClassName: 'mermaid-error-icon',
            icon: getIconSync('error', { size: 16 }),
            title: i18n.t('richText.errors.diagramTitle'),
            message,
            actions: source
        }),
        context: container
    });
    container.classList.remove('mermaid-loading', 'mermaid-rendered');
    container.removeAttribute('data-mermaid-render-config');
    container.classList.add('mermaid-error-container');
    container.setAttribute('role', 'status');
    prepareEnterWithPresence(container, container.isConnected, true)();
}

async function renderMermaidDiagram(container: HTMLElement, theme?: MermaidTheme): Promise<void> {
    const encodedDefinition = container.getAttribute('data-mermaid-definition');
    if (!encodedDefinition || !container.isConnected) return;
    const resolveConfig = (): MermaidThemeConfig => ({ ...buildMermaidConfig(container), theme: theme ?? detectCurrentTheme() });
    const config = resolveConfig();
    const key = JSON.stringify([encodedDefinition, computeMermaidConfigKey(config)]);
    const pending = pendingRenders.get(container);
    if (pending?.key === key) return await pending.promise;
    if (container.classList.contains('mermaid-rendered') && container.getAttribute('data-mermaid-render-config') === key) {
        pendingRenders.delete(container);
        return;
    }
    const token = Symbol();
    const isCurrent = (): boolean => container.isConnected && pendingRenders.get(container)?.token === token && container.getAttribute('data-mermaid-definition') === encodedDefinition && computeMermaidConfigKey(resolveConfig()) === computeMermaidConfigKey(config);
    const promise = enqueueMermaidRender(async () => {
        if (!isCurrent()) return;
        const diagramId = generateSecureId({ prefix: 'mermaid', format: 'hex', separator: '-' });
        let diagramDefinition: string | null = null;
        let stage: HTMLElement | null = null;
        try {
            diagramDefinition = decodeBase64Utf8(encodedDefinition);
            applyMermaidConfig(config);
            if (container.classList.contains('mermaid-rendered')) {
                stage = container.ownerDocument.createElement('div');
                stage.className = 'mermaid-render-stage';
                stage.inert = true;
                stage.setAttribute('aria-hidden', 'true');
                container.ownerDocument.body.appendChild(stage);
            }
            const { svg } = await mermaid.render(diagramId, diagramDefinition, stage ?? container);
            if (!isCurrent()) return;
            const sanitizedSvg = securityApi.sanitizeSvg(addNonceToSvgStyles(svg));
            replaceChildrenFromHtml({ element: container, html: addNonceToSvgStyles(sanitizedSvg), context: container });
            container.classList.remove('mermaid-loading', 'mermaid-error-container');
            container.classList.add('mermaid-rendered');
            container.setAttribute('data-mermaid-render-config', key);
        } catch (error) {
            if (!isCurrent()) return;
            renderMermaidFailure(container, ensureError(error), diagramDefinition);
        } finally {
            stage?.remove();
        }
    });
    pendingRenders.set(container, { key, token, promise });
    try {
        await promise;
    } finally {
        if (pendingRenders.get(container)?.promise === promise) pendingRenders.delete(container);
    }
}

async function renderAllMermaidDiagrams(rootElement: HTMLElement, theme?: MermaidTheme): Promise<void> {
    const mermaidContainers = dom.resolveAll('.mermaid-container:not(.mermaid-error-container)', rootElement).filter((node): node is HTMLElement => isHTMLElement(node));
    if (rootElement.matches('.mermaid-container:not(.mermaid-error-container)')) mermaidContainers.unshift(rootElement);
    const renderPromises = mermaidContainers.map((container) => renderMermaidDiagram(container, theme));
    await Promise.all(renderPromises);
    bindMermaidSourceMotion(rootElement);
}

export { renderAllMermaidDiagrams };
