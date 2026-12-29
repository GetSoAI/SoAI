/* SoAI - Shared component support contracts [frontend/assets/ts/core/componentsupport/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

interface ComponentInstance {
    initialize?: ((options?: { force?: boolean | undefined }) => Promise<void | boolean> | void | boolean) | undefined;
    destroy?: (() => Promise<void | boolean> | void | boolean) | undefined;
}

interface RegistryOptions {
    autoInitialize?: boolean;
    priority?: number;
}

interface ComponentMeta {
    component: ComponentInstance;
    options: Required<RegistryOptions>;
    initialized: boolean;
    initializing: boolean;
    initialization: Promise<void> | null;
}

export type { ComponentInstance, ComponentMeta, RegistryOptions };
