/* SoAI - Shared frontend syntax highlighter implementation [frontend/assets/ts/core/syntaxhighlighter/SyntaxHighlighter.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { resolvePresentedLanguage } from '@core/syntaxhighlighter/service.ts';
import { highlight, highlightElement } from '@core/syntaxhighlighter/render.ts';
import type { HighlightOptions } from '@core/syntaxhighlighter/types.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';

class SyntaxHighlighter {
    readonly #isCodeRecognitionEnabled: () => boolean;

    constructor(isCodeRecognitionEnabled: () => boolean) {
        this.#isCodeRecognitionEnabled = isCodeRecognitionEnabled;
    }

    detectLanguage(content: string): string {
        return resolvePresentedLanguage(content, null, this.#isCodeRecognitionEnabled());
    }

    highlight(content: JsonValue | null | undefined, language: JsonValue | null | undefined, options: HighlightOptions = {}): HTMLPreElement {
        return highlight(content, language, this.#isCodeRecognitionEnabled(), options);
    }

    highlightElement(element: Element | null, options: HighlightOptions = {}): HTMLPreElement | null {
        return highlightElement(element, this.#isCodeRecognitionEnabled(), options);
    }
}

export { SyntaxHighlighter };
