/* SoAI - Translate workspace actions [frontend/assets/ts/pages/translate/actions.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const ACTIONS = Object.freeze({
    source: 'source',
    target: 'target',
    model: 'model',
    text: 'text',
    submit: 'submit',
    stop: 'stop',
    swap: 'swap',
    clear: 'clear',
    copy: 'copy',
    copyDraft: 'copyDraft',
    reload: 'reload'
});

export type TranslateActionId = keyof typeof ACTIONS;
const isTranslateActionId = (value: string | undefined): value is TranslateActionId => value !== undefined && Object.hasOwn(ACTIONS, value);

export { isTranslateActionId };
