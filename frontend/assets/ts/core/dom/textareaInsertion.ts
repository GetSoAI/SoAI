/* SoAI - Text insertion at a textarea selection [frontend/assets/ts/core/dom/textareaInsertion.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const composeTextareaInsertion = (textarea: HTMLTextAreaElement, text: string, mode: 'inline' | 'block'): { value: string; caret: number } => {
    const { value, selectionStart, selectionEnd } = textarea;
    const before = value.slice(0, selectionStart);
    const after = value.slice(selectionEnd);
    const separateBlock = mode === 'block' && selectionStart === selectionEnd;
    const prefix = separateBlock && before !== '' && !before.endsWith('\n') ? '\n\n' : '';
    const suffix = separateBlock && after !== '' && !after.startsWith('\n') ? '\n\n' : '';
    return { value: `${before}${prefix}${text}${suffix}${after}`, caret: before.length + prefix.length + text.length };
};

export { composeTextareaInsertion };
