"""template.yaml: what the AI tutor needs (settings, permissions, a longer API timeout). Reads files only."""
from studypartner.config import Config
from test_template import FUNCTIONS, TEMPLATE, _statements

NOVA = ["arn:${AWS::Partition}:bedrock:*::foundation-model/amazon.nova-*",
        "arn:${AWS::Partition}:bedrock:*:${AWS::AccountId}:inference-profile/us.amazon.nova-*"]
TITAN = "arn:${AWS::Partition}:bedrock:${AWS::Region}::foundation-model/${EmbeddingModelId}"
PROCESS_FUNCTION = "arn:${AWS::Partition}:lambda:${AWS::Region}:${AWS::AccountId}:function:${AWS::StackName}-process"


def _resources(role, sid):
    (statement,) = [s for s in _statements(role) if s["Sid"] == sid]
    assert statement["Effect"] == "Allow"
    resources = statement["Resource"] if isinstance(statement["Resource"], list) else [statement["Resource"]]
    return statement["Action"], [resource["Sub"] for resource in resources]


def test_tutor_parameters_match_the_code_defaults():
    parameters, defaults = TEMPLATE["Parameters"], Config()
    assert parameters["EmbeddingModelId"]["Default"] == defaults.embedding_model_id == "amazon.titan-embed-text-v2:0"
    assert float(parameters["PriceEmbeddingPer1KTokensUsd"]["Default"]) == defaults.price_embedding_per_1k_usd == 0.00002
    assert "bedrock/pricing" in parameters["PriceEmbeddingPer1KTokensUsd"]["Description"]
    assert parameters["TutorDailyLimit"]["Default"] == defaults.tutor_daily_limit == 30      # SPEC section 11
    assert parameters["TutorDailyLimit"]["MinValue"] == 0

    variables = TEMPLATE["Globals"]["Function"]["Environment"]["Variables"]
    assert variables["EMBEDDING_MODEL_ID"] == {"Ref": "EmbeddingModelId"}
    assert variables["PRICE_EMBEDDING_PER_1K_USD"] == {"Ref": "PriceEmbeddingPer1KTokensUsd"}
    assert variables["TUTOR_DAILY_LIMIT"] == {"Ref": "TutorDailyLimit"}
    env = {"EMBEDDING_MODEL_ID": "other-model", "PRICE_EMBEDDING_PER_1K_USD": "0.5", "TUTOR_DAILY_LIMIT": "3"}
    configured = Config.from_env(env)
    assert (configured.embedding_model_id, configured.price_embedding_per_1k_usd, configured.tutor_daily_limit) == \
        ("other-model", 0.5, 3)


def test_the_api_function_may_call_the_models_and_start_an_index_build():
    assert _resources("ApiRole", "InvokeNovaModels") == ("bedrock:InvokeModel", NOVA)
    assert _resources("ApiRole", "InvokeEmbeddingModel") == ("bedrock:InvokeModel", [TITAN])
    assert _resources("ApiRole", "StartTutorIndexBuild") == ("lambda:InvokeFunction", [PROCESS_FUNCTION])
    # The processing function builds the index, so it needs the embedding model too.
    assert _resources("ProcessRole", "InvokeEmbeddingModel") == ("bedrock:InvokeModel", [TITAN])
    assert _resources("ProcessRole", "InvokeNovaModels") == ("bedrock:InvokeModel", NOVA)
    assert not [s for s in _statements("WebRole") if "bedrock" in str(s["Action"])]


def test_the_api_function_has_time_and_memory_for_a_chat_request():
    api = FUNCTIONS["ApiFunction"]["Properties"]
    assert (api["MemorySize"], api["Timeout"]) == (1024, 30)
    defaults = Config()
    # One model call (read timeout) must fit into the time budget, and the budget into the Lambda timeout.
    assert defaults.tutor_read_timeout_s < defaults.tutor_time_budget_s < api["Timeout"]
    # A Function URL waits for the whole answer: the Lambda must not be killed before a worst-case call ends.
    assert defaults.tutor_time_budget_s + 2 <= api["Timeout"]
