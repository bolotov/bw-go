import os
from pathlib import Path
from bw.config import Config
from bw.language import LanguageSettings
from bw.pipeline import ROOT_DIR
from bw.rewriters import (
    ComplexDestructuringRewriter,
    DocStringToCommentRewriter,
    FStringJoinRewriter,
    ComprehensionRewriter, GeneratorRewriter,
    IgnoredAssignRewriter,
    InferredAnnAssignRewriter,
    LoopElseRewriter,
    PrintBoolRewriter,
    PythonMainRewriter,
    UnpackScopeRewriter,
    WithToBlockTransformer,
)
from typing import Mapping

from .inference import infer_go_types
from .rewriters import (
    GoMethodCallRewriter,
    GoNoneCompareRewriter,
    GoVisibilityRewriter,
    GoIfExpRewriter,
    GoStringJoinRewriter,
    GoStringSplitRewriter,
    GoPropagateTypeAnnotation,
)
from .transpiler import (
    GoTranspiler,
)


def settings(
        config: Config | None = None,
        env: Mapping[str, str] = os.environ,
) -> LanguageSettings:
    config_filename = "revive.toml"
    cwd = Path.cwd()

    if os.path.exists(cwd / config_filename):
        revive_config = cwd / config_filename
    elif os.path.exists(ROOT_DIR / config_filename):
        revive_config = ROOT_DIR / config_filename
    else:
        revive_config = None

    if revive_config:
        linter_to_use = (
            "revive",
            "--config",
            str(revive_config),
        )
    else:
        linter_to_use = ("revive", "", "")

    # Build transpiler first to access its properties
    transpiler = GoTranspiler()

    # -------------------------------------------------------------------------
    # 🏗️ REWRITERS (Declarative Pipeline)
    # -------------------------------------------------------------------------

    # 1. Standard structural rewriters (pre-inference)
    rewriters = (
        ComplexDestructuringRewriter(transpiler),
        ComprehensionRewriter(transpiler), GeneratorRewriter(transpiler),
        PythonMainRewriter(transpiler),
        # Go uses f-strings from 1.20+, but we use join for compatibility
        FStringJoinRewriter(transpiler),
        DocStringToCommentRewriter(transpiler),
        WithToBlockTransformer(transpiler),
        IgnoredAssignRewriter(transpiler, unpack=True, keep_ignored=True),
        GoNoneCompareRewriter(),
        GoVisibilityRewriter(),
        GoIfExpRewriter(),
        GoStringJoinRewriter(),
        GoStringSplitRewriter(),
    )

    # 2. Finalization rewriters (post-inference)
    post_rewriters = (
        PrintBoolRewriter(transpiler, use_conditional_if=True),
        UnpackScopeRewriter(transpiler),
        LoopElseRewriter(transpiler),
        InferredAnnAssignRewriter(transpiler),
        GoMethodCallRewriter(),
        GoPropagateTypeAnnotation(),
    )

    return LanguageSettings(
        transpiler=transpiler,
        ext=".go",
        display_name="Go",
        formatter=(
            "gofmt",
            "-w",
        ),
        rewriters=rewriters,
        transformers=(infer_go_types,),
        post_rewriters=post_rewriters,
        linter=linter_to_use,
        indent="\t",
    )
