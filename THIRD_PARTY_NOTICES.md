# ProbeLab 第三方组件与许可证声明（Windows x64 预发布便携包）

ProbeLab 本体采用 **Apache License 2.0**（详见同目录 [LICENSE](LICENSE)）。本声明面向 **Windows x64 便携预发布包（`2.1.0-rc.3` · pre-release，未做代码签名）**，同时随压缩包附带可复现采集的上游许可证原文目录 **`THIRD_PARTY_LICENSES/`**（含完整索引 `THIRD_PARTY_LICENSES/INDEX.md` 与 `THIRD_PARTY_LICENSES/license_inventory.json`）。

> **可复现采集说明**：`THIRD_PARTY_LICENSES/` 由 [scripts/collect_third_party_licenses.py](scripts/collect_third_party_licenses.py) 在离线打包时直接从本机已安装的上游运行环境、Python 发行包元数据（`*.dist-info`）与前端非开发期依赖（`frontend/package-lock.json` + `frontend/node_modules`）原样采集，共收录 **377 份**上游许可与版权文件，**未编造任何许可证正文或法律结论**。

---

## 1. 运行时、冻结引导层与随附原生 DLL

| 组件 | 版本 / 来源 | 许可证 | 随包上游原文位置 | 说明 |
| --- | --- | --- | --- | --- |
| CPython Windows x64 运行时 | 3.14.0（`python314.dll`、`python3.dll` 等） | PSF-2.0（含 Microsoft Distributable Code 声明与标准库组件声明） | `THIRD_PARTY_LICENSES/cpython-and-bootloader/cpython-3.14-LICENSE.txt` | 便携运行必需；不含 `tkinter`/`tcl`/`tk` |
| PyInstaller Bootloader | 6.19.0 | GPL-2.0-or-later WITH Bootloader-exception | `THIRD_PARTY_LICENSES/cpython-and-bootloader/pyinstaller-6.19.0-COPYING.txt` | 仅冻结启动引导层使用，Bootloader Exception 允许随非 GPL 应用分发 |
| pyinstaller-hooks-contrib | 2026.2 | GPL-2.0-or-later OR Apache-2.0 | `THIRD_PARTY_LICENSES/cpython-and-bootloader/pyinstaller-hooks-contrib-2026.2-LICENSE` | 打包期钩子元数据，按 Apache-2.0 兼容条款纳入说明 |
| NumPy 原生数值库（`numpy.libs/libscipy_openblas64_*.dll`） | 随 `numpy==2.5.5` Windows wheel 分发 | OpenBLAS (BSD-3-Clause)、LAPACK (BSD-3-Clause)、GCC Runtime Library (GPL-3.0 with GCC Runtime Library Exception 3.1) | `THIRD_PARTY_LICENSES/python/numpy-2.5.5/LICENSE.txt` | 原文已包含 OpenBLAS、LAPACK 与 libgfortran/GCC Runtime Exception 完整声明 |
| Microsoft VC++ / UCRT 运行时 DLL（`VCRUNTIME140.dll`、`VCRUNTIME140_1.dll`、`ucrtbase.dll`、`api-ms-win-*.dll`、`numpy.libs/msvcp140-*.dll`） | 随 CPython 3.14 与 NumPy Windows wheel 分发 | Microsoft Distributable Code 条款 | `THIRD_PARTY_LICENSES/cpython-and-bootloader/cpython-3.14-LICENSE.txt`（内置 Microsoft Distributable Code 声明段落） | 仅随 Windows 应用合法再分发，不得单独拆用 |
| OpenSSL 3.x / libffi / SQLite 原生 DLL（`libcrypto-3-x64.dll`、`libssl-3-x64.dll`、`libffi-8.dll`、`sqlite3.dll`） | 随 CPython 3.14 Windows 运行时分发 | OpenSSL 3.x：Apache-2.0（正文见根目录 `LICENSE`）；libffi：MIT；SQLite：Public Domain | 见第 4 节如实披露说明 | CPython 本地运行目录未附带此 3 项的独立许可文件，见下方核查说明 |

---

## 2. 后端 Python 运行期依赖（共 32 项，严格来自 `backend/.venv` 白名单）

构建脚本已确保项目 `backend/.venv/Lib/site-packages` 优先于系统目录，并显式排除 `pytest`、`pluggy`、`iniconfig`、`Pygments`、`tkinter`、`torch`、`playwright` 以及任何宿主环境残留可选包（`Cython`、`cryptography`、`werkzeug`、`markupsafe`、`tqdm`、`attrs`、`psutil`、`watchfiles`、`orjson`、`httptools`、`zstandard` 等）。以下全部 **32 项**均已随包收录上游许可原文（位于 `THIRD_PARTY_LICENSES/python/<包名>-<版本>/`）：

| 组件 | 版本 | 许可证（取自上游 dist-info 元数据） |
| --- | --- | --- |
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| certifi | 2026.11.20 | **MPL-2.0**（原文见 `THIRD_PARTY_LICENSES/python/certifi-2026.11.20/LICENSE`；上游源码：<https://github.com/certifi/python-certifi>） |
| click | 8.5.1 | BSD-3-Clause |
| colorama | 0.4.6 | BSD-3-Clause |
| defusedxml | 0.7.1 | PSF-2.0 |
| fastapi | 0.168.3 | MIT |
| h11 | 0.16.0 | MIT |
| httpcore | 1.0.9 | BSD-3-Clause |
| httpx | 0.29.0 | BSD-3-Clause |
| idna | 3.22 | BSD-3-Clause |
| lxml | 6.2.1 | BSD-3-Clause（含 `LICENSE.txt` 与 `LICENSES.txt`） |
| nibabel | 5.5.0 | MIT |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0（含 17 份上游子组件许可原文及 OpenBLAS/LAPACK/GCC Runtime Exception） |
| opentelemetry-api | 1.46.2 | Apache-2.0 |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| pillow | 13.0.0 | MIT-CMU |
| pydantic | 2.14.4 | MIT |
| pydantic_core | 2.50.5 | MIT |
| pydicom | 3.0.2 | MIT |
| pypdf | 7.4.2 | BSD-3-Clause |
| python-docx | 1.2.0 | MIT |
| python-multipart | 0.0.37 | Apache-2.0 |
| python-pptx | 1.0.2 | MIT |
| PyYAML | 6.0.5 | MIT |
| starlette | 1.11.2 | BSD-3-Clause |
| typing-inspection | 0.4.5 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| uvicorn | 0.58.0 | BSD-3-Clause |
| websockets | 17.4 | BSD-3-Clause |
| xlsxwriter | 3.3.7 | BSD-2-Clause |

---

## 3. 前端编译静态资源与运行期依赖（`frontend/dist`，共 321 项非开发依赖）

`frontend/dist` 仅包含 Vite 生产构建产物（已排除 `.map` 调试文件）。`THIRD_PARTY_LICENSES/frontend/` 按 `frontend/package-lock.json` 自动收录了全部 **321 项**非开发期直接与传递依赖中 **319 项**附带的上游许可/版权文件（完整清单见 `THIRD_PARTY_LICENSES/INDEX.md`）。另两项的许可原文见第 4 节。主要直接依赖如下：

| 组件 | 版本 | 许可证 | 随包上游原文位置 / 选用说明 |
| --- | --- | --- | --- |
| react / react-dom | 19.3.1 | MIT | `THIRD_PARTY_LICENSES/frontend/react-19.3.1/LICENSE` 等 |
| lucide-react | 0.475.0 | ISC | `THIRD_PARTY_LICENSES/frontend/lucide-react-0.475.0/LICENSE` |
| marked | 15.0.12 | MIT | `THIRD_PARTY_LICENSES/frontend/marked-15.0.12/LICENSE.md` |
| dompurify | 3.5.1 | **(MPL-2.0 OR Apache-2.0)** | 本项目按 **Apache-2.0** 分支使用；`THIRD_PARTY_LICENSES/frontend/dompurify-3.5.1/` 同时保留 `LICENSE` 与 `LICENSE-MPL` |
| katex（含 59 个数学字体文件） | 0.16.47 | MIT（上游字体源含 TeX/Computer Modern/AMS 衍生声明，见第 4 节） | `THIRD_PARTY_LICENSES/frontend/katex-0.16.47/LICENSE` |
| mermaid | 11.17.2 | MIT | `THIRD_PARTY_LICENSES/frontend/mermaid-11.17.2/LICENSE` |
| three | 0.187.0 | MIT | `THIRD_PARTY_LICENSES/frontend/three-0.187.0/LICENSE` |
| molstar | 5.14.0 | MIT | `THIRD_PARTY_LICENSES/frontend/molstar-5.14.0/LICENSE` |
| @xterm/xterm / @xterm/addon-fit | 6.0.0 / 0.11.0 | MIT | `THIRD_PARTY_LICENSES/frontend/_xterm_xterm-6.0.0/LICENSE` 等 |

---

## 4. 随包补充声明

下列文本随本文件一同分发。自动采集清单中的 fastdom 和 strictdom 未单列 LICENSE 文件，许可原文取自相应版本自带的 README。字体项目、原生库的上游文件另列于下方。

本便携包未包含模型权重、推理服务、论文或数据样本、账户和用户配置，也未打包 Electron、CUDA、PyTorch 或 OCR 运行环境。

### fastdom 1.0.12

[Upstream README](https://github.com/wilsonpage/fastdom#license)

```text
(The MIT License)

Copyright (c) 2016 Wilson Page <wilsonpage@me.com>

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the 'Software'), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED 'AS IS', WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```

### strictdom 1.0.1

[Upstream README](https://github.com/wilsonpage/strictdom#license)

```text
(The MIT License)

Copyright (c) 2013 Wilson Page <wilsonpage@me.com>

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the 'Software'), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED 'AS IS', WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```

### KaTeX fonts

[Upstream notice](https://github.com/KaTeX/katex-fonts/blob/master/LICENSE)

```text
The MIT License (MIT)

Copyright (c) 2018 Khan Academy

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### libffi 3.4.4

[Upstream notice](https://github.com/libffi/libffi/blob/v3.4.4/LICENSE)

```text
libffi - Copyright (c) 1996-2022  Anthony Green, Red Hat, Inc and others.
See source files for details.

Permission is hereby granted, free of charge, to any person obtaining
a copy of this software and associated documentation files (the
``Software''), to deal in the Software without restriction, including
without limitation the rights to use, copy, modify, merge, publish,
distribute, sublicense, and/or sell copies of the Software, and to
permit persons to whom the Software is furnished to do so, subject to
the following conditions:

The above copyright notice and this permission notice shall be
included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED ``AS IS'', WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY
CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT,
TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE
SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```

### OpenSSL 3.5.4

[Upstream notice](https://github.com/openssl/openssl/blob/openssl-3.5.4/LICENSE.txt)

```text
Apache License
                           Version 2.0, January 2004
                        https://www.apache.org/licenses/

   TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION

   1. Definitions.

      "License" shall mean the terms and conditions for use, reproduction,
      and distribution as defined by Sections 1 through 9 of this document.

      "Licensor" shall mean the copyright owner or entity authorized by
      the copyright owner that is granting the License.

      "Legal Entity" shall mean the union of the acting entity and all
      other entities that control, are controlled by, or are under common
      control with that entity. For the purposes of this definition,
      "control" means (i) the power, direct or indirect, to cause the
      direction or management of such entity, whether by contract or
      otherwise, or (ii) ownership of fifty percent (50%) or more of the
      outstanding shares, or (iii) beneficial ownership of such entity.

      "You" (or "Your") shall mean an individual or Legal Entity
      exercising permissions granted by this License.

      "Source" form shall mean the preferred form for making modifications,
      including but not limited to software source code, documentation
      source, and configuration files.

      "Object" form shall mean any form resulting from mechanical
      transformation or translation of a Source form, including but
      not limited to compiled object code, generated documentation,
      and conversions to other media types.

      "Work" shall mean the work of authorship, whether in Source or
      Object form, made available under the License, as indicated by a
      copyright notice that is included in or attached to the work
      (an example is provided in the Appendix below).

      "Derivative Works" shall mean any work, whether in Source or Object
      form, that is based on (or derived from) the Work and for which the
      editorial revisions, annotations, elaborations, or other modifications
      represent, as a whole, an original work of authorship. For the purposes
      of this License, Derivative Works shall not include works that remain
      separable from, or merely link (or bind by name) to the interfaces of,
      the Work and Derivative Works thereof.

      "Contribution" shall mean any work of authorship, including
      the original version of the Work and any modifications or additions
      to that Work or Derivative Works thereof, that is intentionally
      submitted to Licensor for inclusion in the Work by the copyright owner
      or by an individual or Legal Entity authorized to submit on behalf of
      the copyright owner. For the purposes of this definition, "submitted"
      means any form of electronic, verbal, or written communication sent
      to the Licensor or its representatives, including but not limited to
      communication on electronic mailing lists, source code control systems,
      and issue tracking systems that are managed by, or on behalf of, the
      Licensor for the purpose of discussing and improving the Work, but
      excluding communication that is conspicuously marked or otherwise
      designated in writing by the copyright owner as "Not a Contribution."

      "Contributor" shall mean Licensor and any individual or Legal Entity
      on behalf of whom a Contribution has been received by Licensor and
      subsequently incorporated within the Work.

   2. Grant of Copyright License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      copyright license to reproduce, prepare Derivative Works of,
      publicly display, publicly perform, sublicense, and distribute the
      Work and such Derivative Works in Source or Object form.

   3. Grant of Patent License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      (except as stated in this section) patent license to make, have made,
      use, offer to sell, sell, import, and otherwise transfer the Work,
      where such license applies only to those patent claims licensable
      by such Contributor that are necessarily infringed by their
      Contribution(s) alone or by combination of their Contribution(s)
      with the Work to which such Contribution(s) was submitted. If You
      institute patent litigation against any entity (including a
      cross-claim or counterclaim in a lawsuit) alleging that the Work
      or a Contribution incorporated within the Work constitutes direct
      or contributory patent infringement, then any patent licenses
      granted to You under this License for that Work shall terminate
      as of the date such litigation is filed.

   4. Redistribution. You may reproduce and distribute copies of the
      Work or Derivative Works thereof in any medium, with or without
      modifications, and in Source or Object form, provided that You
      meet the following conditions:

      (a) You must give any other recipients of the Work or
          Derivative Works a copy of this License; and

      (b) You must cause any modified files to carry prominent notices
          stating that You changed the files; and

      (c) You must retain, in the Source form of any Derivative Works
          that You distribute, all copyright, patent, trademark, and
          attribution notices from the Source form of the Work,
          excluding those notices that do not pertain to any part of
          the Derivative Works; and

      (d) If the Work includes a "NOTICE" text file as part of its
          distribution, then any Derivative Works that You distribute must
          include a readable copy of the attribution notices contained
          within such NOTICE file, excluding those notices that do not
          pertain to any part of the Derivative Works, in at least one
          of the following places: within a NOTICE text file distributed
          as part of the Derivative Works; within the Source form or
          documentation, if provided along with the Derivative Works; or,
          within a display generated by the Derivative Works, if and
          wherever such third-party notices normally appear. The contents
          of the NOTICE file are for informational purposes only and
          do not modify the License. You may add Your own attribution
          notices within Derivative Works that You distribute, alongside
          or as an addendum to the NOTICE text from the Work, provided
          that such additional attribution notices cannot be construed
          as modifying the License.

      You may add Your own copyright statement to Your modifications and
      may provide additional or different license terms and conditions
      for use, reproduction, or distribution of Your modifications, or
      for any such Derivative Works as a whole, provided Your use,
      reproduction, and distribution of the Work otherwise complies with
      the conditions stated in this License.

   5. Submission of Contributions. Unless You explicitly state otherwise,
      any Contribution intentionally submitted for inclusion in the Work
      by You to the Licensor shall be under the terms and conditions of
      this License, without any additional terms or conditions.
      Notwithstanding the above, nothing herein shall supersede or modify
      the terms of any separate license agreement you may have executed
      with Licensor regarding such Contributions.

   6. Trademarks. This License does not grant permission to use the trade
      names, trademarks, service marks, or product names of the Licensor,
      except as required for reasonable and customary use in describing the
      origin of the Work and reproducing the content of the NOTICE file.

   7. Disclaimer of Warranty. Unless required by applicable law or
      agreed to in writing, Licensor provides the Work (and each
      Contributor provides its Contributions) on an "AS IS" BASIS,
      WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or
      implied, including, without limitation, any warranties or conditions
      of TITLE, NON-INFRINGEMENT, MERCHANTABILITY, or FITNESS FOR A
      PARTICULAR PURPOSE. You are solely responsible for determining the
      appropriateness of using or redistributing the Work and assume any
      risks associated with Your exercise of permissions under this License.

   8. Limitation of Liability. In no event and under no legal theory,
      whether in tort (including negligence), contract, or otherwise,
      unless required by applicable law (such as deliberate and grossly
      negligent acts) or agreed to in writing, shall any Contributor be
      liable to You for damages, including any direct, indirect, special,
      incidental, or consequential damages of any character arising as a
      result of this License or out of the use or inability to use the
      Work (including but not limited to damages for loss of goodwill,
      work stoppage, computer failure or malfunction, or any and all
      other commercial damages or losses), even if such Contributor
      has been advised of the possibility of such damages.

   9. Accepting Warranty or Additional Liability. While redistributing
      the Work or Derivative Works thereof, You may choose to offer,
      and charge a fee for, acceptance of support, warranty, indemnity,
      or other liability obligations and/or rights consistent with this
      License. However, in accepting such obligations, You may act only
      on Your own behalf and on Your sole responsibility, not on behalf
      of any other Contributor, and only if You agree to indemnify,
      defend, and hold each Contributor harmless for any liability
      incurred by, or claims asserted against, such Contributor by reason
      of your accepting any such warranty or additional liability.

   END OF TERMS AND CONDITIONS
```

### SQLite

[Upstream notice](https://github.com/sqlite/sqlite/blob/master/src/sqlite.h.in)

```text
/*
** 2001-09-15
**
** The author disclaims copyright to this source code.  In place of
** a legal notice, here is a blessing:
**
**    May you do good and not evil.
**    May you find forgiveness for yourself and forgive others.
**    May you share freely, never taking more than you give.
**
*/
```
