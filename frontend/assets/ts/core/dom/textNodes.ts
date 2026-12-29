/* SoAI - Ordered descendant text traversal [frontend/assets/ts/core/dom/textNodes.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const collectTextNodes = (root: HTMLElement): Text[] => {
    const walker = root.ownerDocument.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const nodes: Text[] = [];
    let node = walker.nextNode();
    while (node !== null) {
        if (node instanceof Text) nodes.push(node);
        node = walker.nextNode();
    }
    return nodes;
};

const resolveTextNodeOffset = (nodes: readonly Text[], textOffset: number): { node: Text; offset: number } | null => {
    let remaining = textOffset;
    for (const node of nodes) {
        if (remaining <= node.length) return { node, offset: remaining };
        remaining -= node.length;
    }
    return null;
};

export { collectTextNodes, resolveTextNodeOffset };
