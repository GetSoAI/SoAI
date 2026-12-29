/* SoAI - Presence motion public surface [frontend/assets/ts/core/animations/presence/public.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export { insertWithPresence, removeWithPresence, resolveNextPresenceAnchor } from '@core/animations/presence/presenceDom.ts';
export { PRESENCE_SIGNATURE_ATTRIBUTE, reconcilePresenceList } from '@core/animations/presence/presenceList.ts';
export { createPresenceRuntime } from '@core/animations/presence/presenceRuntime.ts';
export { reconcilePresenceExit, PRESENCE_EXITING_SELECTOR, exitWithPresence, isPresenceExiting, prepareEnterWithPresence, requestPresenceEnter, setPresenceHidden } from '@core/animations/presence/presenceTransitions.ts';
export { animatePresenceExit, animatePresenceMorph, deferUntilPresenceEntersSettle, deferUntilPresenceExitsSettle, finishPresenceAnimations, hasPresenceAnimationInSubtree, isPresenceAnimating, isPresenceMorphing, measurePresenceSize, preparePresenceEnter, resolvePresenceAnimation, stopPresenceAnimation } from '@core/animations/presence/presenceMotion.ts';
export type { PresenceSize } from '@core/animations/presence/presenceMotion.ts';
export { readPresenceTokens } from '@core/animations/presence/presenceTokens.ts';
