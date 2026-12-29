/* SoAI - Studio composer catalog types [frontend/assets/ts/pages/studio/contracts/catalogDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ImageSourcePreparation } from '@core/api/contracts/imageModelContracts.ts';
import type { StudioCandidateExclusion, StudioGeometry, StudioOperationMember, StudioUpscaleConstraint } from '@core/api/contracts/studioContextContracts.ts';
import type { StudioOperation } from '@core/api/contracts/studioContracts.ts';

export type StudioSizeSpec = { type: 'fixed'; sizes: StudioGeometry[] } | { type: 'grid'; minimum: StudioGeometry; maximum: StudioGeometry; alignment: StudioGeometry; maximumPixels: number };

export const TUNABLE_ROLES: readonly string[] = ['num_inference_steps', 'guidance_scale', 'strength'];

export interface StudioParameterSpec {
    role: string;
    type: string;
    minimum: number | null;
    maximum: number | null;
    hasDefault: boolean;
    defaultValue: number | string | null;
    fixed: boolean;
    divergent: boolean;
    requiresMask: boolean;
}

export interface StudioReferenceSpec {
    minimum: number;
    maximum: number;
    maximumPixels: number;
    contentTypes: string[];
    preparationPolicy: 'preserve' | 'fit';
}

export interface StudioReachConstraint {
    size: StudioSizeSpec;
    outputPixels: number;
    executionPixels: number;
    sourcePixels: number;
    allowUpscalePadding: boolean;
    preparation: ImageSourcePreparation;
    factors: readonly number[];
}

export interface StudioOperationSpec {
    operation: StudioOperation;
    candidates: string[];
    excluded: StudioCandidateExclusion[];
    members: StudioOperationMember[];
    size: StudioSizeSpec | null;
    parameters: ReadonlyMap<string, StudioParameterSpec>;
    maxCount: number;
    references: StudioReferenceSpec;
    maskMode: 'forbidden' | 'optional' | 'required';
    promptSemantics: 'none' | 'instruction' | 'result_description';
    positiveTokens: number | null;
    preservation: string;
    upscale: StudioUpscaleConstraint | null;
    reach: StudioReachConstraint[];
    defaultError: string | null;
}

export interface StudioModelDisplay {
    title: string;
    subtitle: string;
    repo: string | null;
    quantizationSource?: string;
}

export interface StudioCatalogModel {
    id: string;
    name: string;
    type: 'model' | 'pool';
    builtIn: boolean;
    display: StudioModelDisplay;
    operations: Partial<Record<StudioOperation, StudioOperationSpec>>;
    unavailable: Partial<Record<StudioOperation, StudioCandidateExclusion[]>>;
}

export interface StudioUnavailableEntry {
    id: string;
    display: StudioModelDisplay;
    operations: Partial<Record<StudioOperation, StudioCandidateExclusion[]>>;
}

export interface StudioCatalog {
    runtimeId: string;
    maximumOutputPixels: number;
    models: StudioCatalogModel[];
    unavailable: StudioUnavailableEntry[];
}
