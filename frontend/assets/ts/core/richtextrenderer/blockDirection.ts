/* SoAI - Rich text base direction of long blocks [frontend/assets/ts/core/richtextrenderer/blockDirection.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { hasRtlScriptLetters } from '@core/localization/textDirection.ts';

type RichTextBlockDirection = 'auto' | 'ltr' | 'rtl';

const AUTO_DIRECTION_TAG_LIMIT = 500;

const exceedsAutoDirectionTagLimit = (html: string): boolean => {
    let tagCount = 0;
    let tagStart = html.indexOf('<');
    while (tagStart !== -1) {
        tagCount += 1;
        if (tagCount > AUTO_DIRECTION_TAG_LIMIT) return true;
        tagStart = html.indexOf('<', tagStart + 1);
    }
    return false;
};

const resolveFirstLetterDirection = (html: string): 'ltr' | 'rtl' => {
    let isolatedDepth = 0;
    for (const token of html.matchAll(/<(\/?)([a-z][a-z0-9]*)([^>]*)>|[^<]+/gi)) {
        const tagName = token[2];
        if (tagName === undefined) {
            const letter = isolatedDepth === 0 ? /\p{Letter}/u.exec(token[0].replace(/&#?\w+;/g, ' ')) : null;
            if (letter !== null) return hasRtlScriptLetters(letter[0]) ? 'rtl' : 'ltr';
            continue;
        }
        const attributes = token[3] ?? '';
        if (attributes.endsWith('/') || /^(?:br|hr|img|input)$/i.test(tagName)) continue;
        if (token[1] === '/') isolatedDepth = Math.max(0, isolatedDepth - 1);
        else if (isolatedDepth > 0 || /\sdir=/i.test(attributes)) isolatedDepth += 1;
    }
    return 'ltr';
};

const resolveRichTextBlockDirection = (html: string): RichTextBlockDirection => (exceedsAutoDirectionTagLimit(html) ? resolveFirstLetterDirection(html) : 'auto');

export { resolveRichTextBlockDirection };
