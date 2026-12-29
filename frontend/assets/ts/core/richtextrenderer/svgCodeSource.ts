/* SoAI - SVG code source recognition [frontend/assets/ts/core/richtextrenderer/svgCodeSource.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const isSvgCodeSource = (source: string): boolean => {
    let content = source.trimStart();
    if (/^<\?xml\s/i.test(content)) {
        const end = content.indexOf('?>');
        if (end < 0) return false;
        content = content.slice(end + 2).trimStart();
    }
    while (content.startsWith('<!--')) {
        const end = content.indexOf('-->', 4);
        if (end < 0) return false;
        content = content.slice(end + 3).trimStart();
    }
    const root = /^<([a-z][\w:-]*)(?=[\s/>])/i.exec(content);
    return root?.[1]?.toLowerCase() === 'svg';
};

export { isSvgCodeSource };
