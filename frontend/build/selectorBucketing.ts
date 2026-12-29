/* SoAI - PostCSS selector expansion that keeps Blink rule buckets usable [frontend/build/selectorBucketing.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import selectorParser from 'postcss-selector-parser';
import type { Node as SelectorNode, Pseudo, Selector } from 'postcss-selector-parser';

type Specificity = readonly [number, number, number];

interface SelectorBucketingRule {
    selector: string;
    parent?: { type: string } | undefined;
}

interface SelectorBucketingRoot {
    walkRules(callback: (rule: SelectorBucketingRule) => void): void;
}

const ZERO_SPECIFICITY: Specificity = [0, 0, 0];
const BRANCHING_PSEUDOS: ReadonlySet<string> = new Set([':is', ':where']);
const MAXIMUM_SPECIFICITY_PSEUDOS: ReadonlySet<string> = new Set([':is', ':not', ':has']);
const UNEXPANDABLE_ARGUMENT_PATTERN = /::|:-|:has\(|\||&/u;

const addSpecificity = (left: Specificity, right: Specificity): Specificity => [left[0] + right[0], left[1] + right[1], left[2] + right[2]];

const compareSpecificity = (left: Specificity, right: Specificity): number => left[0] - right[0] || left[1] - right[1] || left[2] - right[2];

const readPseudoSpecificity = (node: Pseudo): Specificity => {
    if (node.value.startsWith('::')) return [0, 0, 1];
    if (node.value === ':where') return ZERO_SPECIFICITY;
    if (MAXIMUM_SPECIFICITY_PSEUDOS.has(node.value)) return node.nodes.map(readSelectorSpecificity).reduce((highest, current) => (compareSpecificity(current, highest) > 0 ? current : highest), ZERO_SPECIFICITY);
    if (node.value === ':nth-child' || node.value === ':nth-last-child') return node.nodes.map(readSelectorSpecificity).reduce((highest, current) => (compareSpecificity(current, highest) > 0 ? current : highest), [0, 1, 0]);
    return [0, 1, 0];
};

const readNodeSpecificity = (node: SelectorNode): Specificity => {
    if (node.type === 'id') return [1, 0, 0];
    if (node.type === 'class' || node.type === 'attribute') return [0, 1, 0];
    if (node.type === 'tag') return [0, 0, 1];
    return node.type === 'pseudo' ? readPseudoSpecificity(node) : ZERO_SPECIFICITY;
};

function readSelectorSpecificity(selector: Selector): Specificity {
    return selector.nodes.reduce<Specificity>((total, node) => addSpecificity(total, readNodeSpecificity(node)), ZERO_SPECIFICITY);
}

const readRightmostCompound = (selector: Selector): readonly SelectorNode[] => {
    const lastCombinator = selector.nodes.findLastIndex((node) => node.type === 'combinator');
    return selector.nodes.slice(lastCombinator + 1);
};

const isBranchingPseudo = (node: SelectorNode): node is Pseudo => node.type === 'pseudo' && BRANCHING_PSEUDOS.has(node.value);

const resolveExpandablePseudo = (selector: Selector): Pseudo | null => {
    const compound = readRightmostCompound(selector);
    if (compound.some((node) => node.type === 'class' || node.type === 'id' || node.type === 'attribute' || node.type === 'tag' || (isBranchingPseudo(node) && node.nodes.length === 1))) return null;
    const pseudo = compound.find((node): node is Pseudo => isBranchingPseudo(node) && node.nodes.length > 1) ?? null;
    if (pseudo === null || pseudo.nodes.some((argument) => UNEXPANDABLE_ARGUMENT_PATTERN.test(argument.toString()))) return null;
    if (pseudo.value === ':is') {
        const [first, ...rest] = pseudo.nodes.map(readSelectorSpecificity);
        if (first === undefined || rest.some((current) => compareSpecificity(current, first) !== 0)) return null;
    }
    return pseudo;
};

const expandSelector = (selector: Selector): readonly string[] => {
    const pseudo = resolveExpandablePseudo(selector);
    if (pseudo === null) return [selector.toString()];
    const position = selector.index(pseudo);
    return pseudo.nodes.map((argument) => {
        const branch = selector.clone();
        const target = branch.at(position);
        if (target.type !== 'pseudo') throw new Error('Selector expansion lost its branching pseudo-class');
        target.nodes = [argument.clone()];
        return branch.toString();
    });
};

const expandSelectorList = (selectorList: string): string => {
    const branches: string[] = [];
    selectorParser((root) => {
        root.each((selector) => {
            branches.push(...expandSelector(selector));
        });
    }).processSync(selectorList, { lossless: false });
    return branches.join(', ');
};

const isKeyframesParent = (parent: SelectorBucketingRule['parent']): boolean => parent?.type === 'atrule' && 'name' in parent && typeof parent.name === 'string' && parent.name.endsWith('keyframes');

const createSelectorBucketingPlugin = () => ({
    postcssPlugin: 'soai-selector-bucketing',
    OnceExit(root: SelectorBucketingRoot): void {
        root.walkRules((rule) => {
            if (!isKeyframesParent(rule.parent)) rule.selector = expandSelectorList(rule.selector);
        });
    }
});

export { createSelectorBucketingPlugin, expandSelectorList };
