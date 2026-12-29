/* SoAI - Wizard AI setup model catalog [frontend/assets/ts/pages/wizard/services/aisetup/catalog/constants.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

type ModelCatalogUseCase = 'advanced' | 'balanced' | 'reasoning' | 'light';

interface ModelCatalogEntry {
    id: string;
    name: string;
    family: string;
    qualityOrder: number;
    useCase: ModelCatalogUseCase;
    pluginName: string;
    repository: string;
    file: string;
    quantization: string;
    downloadBytes: number;
    memoryNeededBytes: number;
    architecture: 'dense' | 'moe';
    parametersTotalB: number;
    parametersActiveB: number;
}

const MODEL_CATALOG: readonly ModelCatalogEntry[] = Object.freeze([
    { id: 'gpt-oss-120b-vision', name: 'gpt-oss 120B Vision', family: 'gpt-oss', qualityOrder: 1, useCase: 'reasoning', pluginName: 'llamacpp', repository: 'SoAIHQ/gpt-oss-120b-VISION-v2-GGUF', file: 'gpt-oss-120b-VISION-v2-MXFP4-00001-of-00002.gguf', quantization: 'MXFP4', downloadBytes: 66020146112, memoryNeededBytes: 68167629760, architecture: 'moe', parametersTotalB: 117, parametersActiveB: 5.1 },
    { id: 'qwen3.8-27b', name: 'Qwen3.8 27B', family: 'Qwen', qualityOrder: 2, useCase: 'advanced', pluginName: 'llamacpp', repository: 'SoAIHQ/Qwen3.8-27B-GGUF', file: 'Qwen3.8-27B-Q4_K_M.gguf', quantization: 'Q4_K_M', downloadBytes: 17738321856, memoryNeededBytes: 21496418240, architecture: 'dense', parametersTotalB: 27, parametersActiveB: 27 },
    { id: 'gemma-4-31b', name: 'Gemma 4 31B', family: 'Gemma', qualityOrder: 3, useCase: 'advanced', pluginName: 'llamacpp', repository: 'SoAIHQ/gemma-4-31B-it-GGUF', file: 'gemma-4-31B-it-Q4_K_M.gguf', quantization: 'Q4_K_M', downloadBytes: 19886021696, memoryNeededBytes: 23644118080, architecture: 'dense', parametersTotalB: 31, parametersActiveB: 31 },
    { id: 'qwen4-35b-a3b', name: 'Qwen4 35B-A3B', family: 'Qwen', qualityOrder: 4, useCase: 'advanced', pluginName: 'llamacpp', repository: 'SoAIHQ/Qwen4-35B-A3B-GGUF', file: 'Qwen4-35B-A3B-Q4_K_M.gguf', quantization: 'Q4_K_M', downloadBytes: 38871942944, memoryNeededBytes: 41019426592, architecture: 'moe', parametersTotalB: 55, parametersActiveB: 3 },
    { id: 'gemma-4-26b-a4b', name: 'Gemma 4 26B-A4B', family: 'Gemma', qualityOrder: 5, useCase: 'balanced', pluginName: 'llamacpp', repository: 'SoAIHQ/gemma-4-26B-A4B-it-GGUF', file: 'gemma-4-26B-A4B-it-Q4_K_M.gguf', quantization: 'Q4_K_M', downloadBytes: 17989076832, memoryNeededBytes: 20136560480, architecture: 'moe', parametersTotalB: 26, parametersActiveB: 4 },
    { id: 'inkling-2-mini', name: 'Inkling-2-Mini', family: 'Inkling', qualityOrder: 6, useCase: 'reasoning', pluginName: 'llamacpp', repository: 'SoAIHQ/Inkling-2-Mini-GGUF', file: 'Inkling-2-Mini-IQ4_NL.gguf', quantization: 'IQ4_NL', downloadBytes: 18269746976, memoryNeededBytes: 20417230624, architecture: 'moe', parametersTotalB: 26, parametersActiveB: 3.4 },
    { id: 'gpt-oss-20b', name: 'gpt-oss 20B Vision', family: 'gpt-oss', qualityOrder: 7, useCase: 'reasoning', pluginName: 'llamacpp', repository: 'SoAIHQ/gpt-oss-20b-VISION-v3-GGUF', file: 'gpt-oss-20b-VISION-v3-MXFP4.gguf', quantization: 'MXFP4', downloadBytes: 14443767904, memoryNeededBytes: 16591251552, architecture: 'moe', parametersTotalB: 21, parametersActiveB: 3.6 },
    { id: 'gemma-4-12b', name: 'Gemma 4 12B', family: 'Gemma', qualityOrder: 8, useCase: 'balanced', pluginName: 'llamacpp', repository: 'SoAIHQ/gemma-4-12B-it-GGUF', file: 'gemma-4-12B-it-Q4_K_M.gguf', quantization: 'Q4_K_M', downloadBytes: 7556499392, memoryNeededBytes: 9703983040, architecture: 'dense', parametersTotalB: 12, parametersActiveB: 12 },
    { id: 'qwen3.5-9b', name: 'Qwen3.5 9B', family: 'Qwen', qualityOrder: 9, useCase: 'balanced', pluginName: 'llamacpp', repository: 'SoAIHQ/Qwen3.5-9B-GGUF', file: 'Qwen3.5-9B-Q4_K_M.gguf', quantization: 'Q4_K_M', downloadBytes: 6698256960, memoryNeededBytes: 8845740608, architecture: 'dense', parametersTotalB: 9, parametersActiveB: 9 },
    { id: 'gemma-4-e4b', name: 'Gemma 4 E4B', family: 'Gemma', qualityOrder: 10, useCase: 'light', pluginName: 'llamacpp', repository: 'SoAIHQ/gemma-4-E4B-it-GGUF', file: 'gemma-4-E4B-it-Q4_K_M.gguf', quantization: 'Q4_K_M', downloadBytes: 6325665280, memoryNeededBytes: 7936278016, architecture: 'dense', parametersTotalB: 4, parametersActiveB: 4 },
    { id: 'qwen3.5-4b', name: 'Qwen3.5 4B', family: 'Qwen', qualityOrder: 11, useCase: 'light', pluginName: 'llamacpp', repository: 'SoAIHQ/Qwen3.5-4B-GGUF', file: 'Qwen3.5-4B-Q4_K_M.gguf', quantization: 'Q4_K_M', downloadBytes: 3455870624, memoryNeededBytes: 5066483360, architecture: 'dense', parametersTotalB: 4, parametersActiveB: 4 },
    { id: 'nemotron-3-nano-4b', name: 'Nemotron 3 Nano 4B', family: 'Nemotron', qualityOrder: 12, useCase: 'light', pluginName: 'llamacpp', repository: 'SoAIHQ/NVIDIA-Nemotron-3-Nano-4B-GGUF', file: 'NVIDIA-Nemotron-3-Nano-4B-Q4_K_M.gguf', quantization: 'Q4_K_M', downloadBytes: 2837077056, memoryNeededBytes: 4447689792, architecture: 'dense', parametersTotalB: 4, parametersActiveB: 4 },
    { id: 'gemma-4-e2b', name: 'Gemma 4 E2B', family: 'Gemma', qualityOrder: 13, useCase: 'light', pluginName: 'llamacpp', repository: 'SoAIHQ/gemma-4-E2B-it-GGUF', file: 'gemma-4-E2B-it-Q4_K_M.gguf', quantization: 'Q4_K_M', downloadBytes: 4413534688, memoryNeededBytes: 6024147424, architecture: 'dense', parametersTotalB: 2, parametersActiveB: 2 },
    { id: 'qwen3.5-2b', name: 'Qwen3.5 2B', family: 'Qwen', qualityOrder: 14, useCase: 'light', pluginName: 'llamacpp', repository: 'SoAIHQ/Qwen3.5-2B-GGUF', file: 'Qwen3.5-2B-Q4_K_M.gguf', quantization: 'Q4_K_M', downloadBytes: 1980392192, memoryNeededBytes: 3591004928, architecture: 'dense', parametersTotalB: 2, parametersActiveB: 2 },
    { id: 'ministral-3-3b', name: 'Ministral 3 3B Instruct', family: 'Mistral', qualityOrder: 15, useCase: 'light', pluginName: 'llamacpp', repository: 'SoAIHQ/Ministral-3-3B-Instruct-2512-GGUF', file: 'Ministral-3-3B-Instruct-2512-Q4_K_M.gguf', quantization: 'Q4_K_M', downloadBytes: 2986799712, memoryNeededBytes: 4597412448, architecture: 'dense', parametersTotalB: 3.4, parametersActiveB: 3.4 }
]);

const findModelCatalogEntry = (catalogId: string | null): ModelCatalogEntry | null => MODEL_CATALOG.find((entry) => entry.id === catalogId) ?? null;

export { MODEL_CATALOG, findModelCatalogEntry };
export type { ModelCatalogEntry, ModelCatalogUseCase };
