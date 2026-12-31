"""Controller and model versions used by the archived comparison."""
CONTROLLERS = {
    "rein": {
        "repository": "https://github.com/youngerous/rein",
        "rev": "ccc4aef29d97e9bdb6ad2971088829a35c6fa72a",
        "files": {
            "src/agents.py": "70c5e62f889a76fa1db49213d79f71645456dc871bfdd865698c21025061e2e7",
            "src/environment.py": "46946f62a387b909890e062bb69ca960561c2366a1b6e4e0d3ef9b1b52707f4a",
            "src/rein.py": "f609690171f41f729adebe9b8f8c0b1ac59c1f7036e8896eb73134cfb4a1d526",
            "assets/prompt_rein.md": "f77ea6521f3915f23d3bbeeaf847baa6d7840b59dd13819c51446fe70480ec0b"
        }
    },
    "SupervisorAgent": {
        "repository": "https://github.com/LINs-lab/SupervisorAgent",
        "rev": "ab116b557b095ae8d45bdf2d61057ce19519d4ff",
        "files": {
            "smolagents_SMAS/src/smolagents/agents.py": "249711fd624cce3d9ab46afd0b8bd0173548dc1b02362c351e98aad229844cfd",
            "smolagents_SMAS/examples/open_deep_research/run_gaia.py": "d5fcd71ae4f27c57b12edda2149f5615bb96c98cf21accf0510175b779f87a03"
        }
    },
    "ACV": {
        "repository": "https://github.com/microsoft/ACV",
        "rev": "994ac15db6fff8a5131bbf5a26e84e352e676796",
        "files": {
            "misc/DoVer/scripts/intervener_trial.py": "15552a910e68c2aef98407993820fc4b313b68549155036e46aef7784141f79f",
            "misc/DoVer/scripts/intervention_recommender_trial.py": "b845bcd696571271e89926db1d76329b58f019a875990b10f322a17bb7ec5453"
        }
    }
}
MODELS = {
    "large": {
        "file": "Qwen2.5-14B-Instruct-Q4_K_M.gguf",
        "sha256": "e47ad95dad6ff848b431053b375adb5d39321290ea2c638682577dafca87c008"
    },
    "phi": {
        "file": "Phi-3.5-mini-instruct-Q4_K_M.gguf",
        "sha256": "e4165e3a71af97f1b4820da61079826d8752a2088e313af0c7d346796c38eff5"
    },
    "qwen": {
        "file": "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
        "sha256": "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597"
    }
}
