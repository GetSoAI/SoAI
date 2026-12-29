/* SoAI - Studio image count slider scale [frontend/assets/ts/pages/studio/mappers/countSliderScaleDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { STUDIO_MAX_TOTAL_IMAGES } from '@pages/studio/state/selectorsDomain.ts';

const LINEAR_COUNT_LIMIT = 20;
const LINEAR_POSITION_LIMIT = LINEAR_COUNT_LIMIT - 1;
const EXPONENTIAL_STEPS = 40;
const COUNT_SLIDER_MAX_POSITION = LINEAR_POSITION_LIMIT + EXPONENTIAL_STEPS;
const LOG_COUNT_STEP = Math.log(STUDIO_MAX_TOTAL_IMAGES / LINEAR_COUNT_LIMIT) / EXPONENTIAL_STEPS;

const countForSliderPosition = (position: number): number => (position <= LINEAR_POSITION_LIMIT ? position + 1 : Math.round(LINEAR_COUNT_LIMIT * Math.exp((position - LINEAR_POSITION_LIMIT) * LOG_COUNT_STEP)));

const sliderPositionForCount = (count: number): number => (count <= LINEAR_COUNT_LIMIT ? count - 1 : LINEAR_POSITION_LIMIT + Math.round(Math.log(count / LINEAR_COUNT_LIMIT) / LOG_COUNT_STEP));

export { COUNT_SLIDER_MAX_POSITION, countForSliderPosition, sliderPositionForCount };
