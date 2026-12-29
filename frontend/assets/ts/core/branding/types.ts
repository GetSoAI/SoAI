/* SoAI - Shared branding contracts [frontend/assets/ts/core/branding/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

type Theme = 'dark' | 'light';
type LogoType = 'small' | 'ui';
type BrandVariant = 'standard' | 'product';

interface LogoConfig {
    dark: string;
    light: string;
    aspectRatio: string;
}

type LogoTypes = Record<LogoType, LogoConfig>;

interface BrandingDescriptor {
    readonly defaultVariant: BrandVariant;
    readonly logos: Readonly<Record<BrandVariant, LogoTypes>>;
}

export type { BrandVariant, BrandingDescriptor, LogoConfig, LogoType, LogoTypes, Theme };
