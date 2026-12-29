# SoAI Optional Third-Party Backend License Notice

SoAI ships plugin code and release-time dependency notices separately from optional backend software that a user may install later from the Web UI.

Optional plugin backend installation is user-triggered. When a user chooses to install a third-party backend, SoAI may download packages, tools, model runtimes, language resources, or other components into a separate managed backend environment. Those components are not bundled inside the SoAI release archive and remain governed by their own upstream licenses.

## Managed Python environments

Whisper downloads Anaconda's Miniconda installer on Linux, macOS and Windows. MeloTTS uses Miniconda on Linux and macOS. vLLM uses Miniconda for some managed environments. Their managed Conda environment commands explicitly select conda-forge. Anaconda's installer and package repositories have separate terms. Packages from conda-forge and Python package indexes carry their own terms. [Miniconda license](https://www.anaconda.com/legal/terms/miniconda), [Anaconda repository terms](https://www.anaconda.com/legal).

## vLLM

The selected vLLM backend can fetch platform-specific wheels, sources or container images for CPU, CUDA, ROCm, XPU, TPU and Apple silicon. Each engine, accelerator package and container component is subject to its own terms. NVIDIA and Intel accelerator packages can carry vendor-specific terms. AMD publishes license information by ROCm component. The Windows vLLM guest has a separate dependency notice and inventory in the Windows distribution. [NVIDIA CUDA terms](https://docs.nvidia.com/cuda/eula/index.html), [Intel software licensing](https://www.intel.com/content/www/us/en/developer/articles/license/end-user-license-agreement.html), [AMD ROCm documentation](https://rocm.docs.amd.com/).

The optional image backend can install wheels with native libraries. For example, the pi-heif wheel includes license material for libheif and libde265.

## MeloTTS

The bundled MeloTTS plugin provides an optional text-to-speech backend installer. The backend installation flow downloads MeloTTS and supporting runtime packages into a managed plugin environment only after the user starts backend installation.

MeloTTS dependencies with GPL or LGPL terms include the following packages.

- `num2words`
- `Distance`
- `pykakasi`
- `unidecode`

SoAI displays a notice about these third-party terms when backend installation starts.

Voice models and language resources downloaded by the backend have their own terms. The upstream English-to-IPA project is MIT-licensed. Linux distributions also provide the optional native dependency notice and inventory for directly declared Conda packages. [English-to-IPA](https://github.com/mphilli/English-to-IPA).
