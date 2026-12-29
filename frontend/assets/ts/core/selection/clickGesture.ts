/* SoAI - Modifier click semantics for active multi-selection [frontend/assets/ts/core/selection/clickGesture.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isEditableInteractionTarget } from '@core/dom/editableTargets.ts';

const isAdditiveSelectionClick = (event: Event | null): boolean => event instanceof MouseEvent && event.button === 0 && (event.ctrlKey || event.metaKey) && !isEditableInteractionTarget(event.target);

const shouldToggleSelectionForClick = (event: Event | null, alreadySelected: boolean): boolean => !alreadySelected || !isAdditiveSelectionClick(event);

export { isAdditiveSelectionClick, shouldToggleSelectionForClick };
