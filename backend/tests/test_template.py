"""Guard rails for template.yaml and samconfig.toml: budget safety and wiring.

These tests read the files only; they never talk to AWS.
"""
import importlib
import importlib.util
import os
import re
from pathlib import Path

import pytest
import yaml

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None

from studypartner.config import Config

ROOT = Path(os.path.abspath(__file__)).parents[2]
TEMPLATE_TEXT = (ROOT / "template.yaml").read_text(encoding="utf-8")
BUCKET_NAME = "${AWS::StackName}-data-${AWS::AccountId}"


class _Loader(yaml.SafeLoader):
    """YAML loader that understands CloudFormation's !Ref / !Sub / !GetAtt / !If tags."""


def _tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    return {suffix: value}


_Loader.add_multi_constructor("!", _tag)
TEMPLATE = yaml.load(TEMPLATE_TEXT, Loader=_Loader)
RESOURCES = TEMPLATE["Resources"]
FUNCTIONS = {name: res for name, res in RESOURCES.items() if res["Type"] == "AWS::Serverless::Function"}
ROLES = {name: res for name, res in RESOURCES.items() if res["Type"] == "AWS::IAM::Role"}


def of_type(resource_type):
    return {name: res["Properties"] for name, res in RESOURCES.items() if res["Type"] == resource_type}


def walk(node):
    """Yield every dict nested anywhere inside `node`."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value)


# --- money and lab constraints --------------------------------------------------------

def test_only_allowed_free_tier_friendly_resource_types_are_used():
    allowed = {"AWS::Serverless::Function", "AWS::Lambda::Permission", "AWS::S3::Bucket",
               "AWS::IAM::Role", "AWS::Logs::LogGroup"}
    used = {res["Type"] for res in RESOURCES.values()}
    assert used <= allowed, f"unexpected resource types: {sorted(used - allowed)}"


@pytest.mark.parametrize("forbidden", [
    "AWS::EC2::", "AWS::RDS::", "AWS::OpenSearchService::", "AWS::KMS::", "AWS::ElastiCache::",
    "AWS::DynamoDB::", "AWS::SQS::", "AWS::ApiGateway", "AWS::Serverless::HttpApi", "AWS::Serverless::Api",
    "AWS::Cognito::", "AWS::CloudFront::", "ReservedConcurrentExecutions:", "ProvisionedConcurrencyConfig:",
    "AutoPublishAlias:",
])
def test_nothing_with_a_fixed_cost_or_blocked_in_the_lab_account(forbidden):
    code_lines = [line for line in TEMPLATE_TEXT.splitlines() if not line.lstrip().startswith("#")]
    assert forbidden not in "\n".join(code_lines)


def test_functions_use_the_expected_runtime_and_sizes():
    globals_ = TEMPLATE["Globals"]["Function"]
    assert globals_["Runtime"] == "python3.13" and globals_["Architectures"] == ["x86_64"]
    assert set(FUNCTIONS) == {"ApiFunction", "ProcessFunction", "WebFunction"}
    api, process, web = (FUNCTIONS[n]["Properties"] for n in ("ApiFunction", "ProcessFunction", "WebFunction"))
    assert (api["MemorySize"], api["Timeout"]) == (1024, 30)      # POST /chat waits for a model answer
    assert (process["MemorySize"], process["Timeout"]) == (2048, 300)
    assert (web["MemorySize"], web["Timeout"]) == (256, 10)
    assert api["FunctionName"] == {"Sub": "${AWS::StackName}-api"}
    assert process["FunctionName"] == {"Sub": "${AWS::StackName}-process"}
    assert web["FunctionName"] == {"Sub": "${AWS::StackName}-web"}


def test_processing_retries_are_bounded():
    config = FUNCTIONS["ProcessFunction"]["Properties"]["EventInvokeConfig"]
    assert config == {"MaximumRetryAttempts": 2, "MaximumEventAgeInSeconds": 3600}
    # Lambda runs an event 1 + MaximumRetryAttempts times; the code gives up after max_attempts.
    assert Config().max_attempts == config["MaximumRetryAttempts"] + 1
    # The "stuck lecture" detector must wait longer than Lambda may still be retrying.
    assert Config().stale_processing_s > config["MaximumEventAgeInSeconds"] + 300


def test_log_groups_expire_after_14_days_and_match_the_function_names():
    groups = of_type("AWS::Logs::LogGroup")
    assert len(groups) == 3
    for name, props in groups.items():
        assert props["RetentionInDays"] == 14, name
    for function, suffix in (("ApiFunction", "api"), ("ProcessFunction", "process"), ("WebFunction", "web")):
        group = FUNCTIONS[function]["Properties"]["LoggingConfig"]["LogGroup"]["Ref"]
        assert groups[group]["LogGroupName"] == {"Sub": "/aws/lambda/${AWS::StackName}-" + suffix}


# --- IAM -----------------------------------------------------------------------------

def test_roles_are_optional_and_functions_never_use_sam_generated_roles():
    assert TEMPLATE["Conditions"]["CreateRole"] == {"Equals": [{"Ref": "ExecutionRoleArn"}, ""]}
    assert TEMPLATE["Parameters"]["ExecutionRoleArn"]["Default"] == ""
    assert len(ROLES) == 3
    for name, role in ROLES.items():
        assert role["Condition"] == "CreateRole", name
        trust = role["Properties"]["AssumeRolePolicyDocument"]["Statement"]
        assert trust == [{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"},
                          "Action": "sts:AssumeRole"}]
        assert "ManagedPolicyArns" not in role["Properties"] and "RoleName" not in role["Properties"]
    for name, function in FUNCTIONS.items():
        props = function["Properties"]
        assert "Policies" not in props, f"{name}: SAM would create a role"
        condition, created, existing = props["Role"]["If"]
        assert condition == "CreateRole" and existing == {"Ref": "ExecutionRoleArn"}
        assert created == {"GetAtt": name.replace("Function", "Role") + ".Arn"}


def _statements(role_name):
    policies = ROLES[role_name]["Properties"]["Policies"]
    return [statement for policy in policies for statement in policy["PolicyDocument"]["Statement"]]


def _actions(role_name):
    actions = set()
    for statement in _statements(role_name):
        value = statement["Action"]
        actions.update([value] if isinstance(value, str) else value)
    return actions


def test_roles_are_least_privilege():
    s3_actions = {"s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket"}
    log_actions = {"logs:CreateLogStream", "logs:PutLogEvents"}
    assert _actions("WebRole") == log_actions
    ai_actions = {"bedrock:InvokeModel", "lambda:InvokeFunction"}
    assert _actions("ApiRole") == log_actions | s3_actions | ai_actions       # the AI tutor runs in the API
    assert _actions("ProcessRole") == log_actions | s3_actions | ai_actions
    for role in ROLES:
        for statement in _statements(role):
            assert statement["Effect"] == "Allow"
            resources = statement["Resource"] if isinstance(statement["Resource"], list) else [statement["Resource"]]
            for resource in resources:
                assert resource != "*" and resource != {"Sub": "*"}, f"{role}: wildcard resource"
                text = resource.get("Sub") or resource.get("GetAtt")
                if statement["Action"] == "bedrock:InvokeModel":
                    assert "amazon.nova-" in text or text.endswith("::foundation-model/${EmbeddingModelId}")
                elif statement["Action"] == "lambda:InvokeFunction":
                    assert text.endswith(":function:${AWS::StackName}-process")
                elif "s3:" in str(statement["Action"]):
                    assert BUCKET_NAME in text
                else:
                    assert text.endswith("LogGroup.Arn")
    assert "*" not in "".join(sorted(_actions("ApiRole") | _actions("ProcessRole") | _actions("WebRole")))


# --- public URLs ---------------------------------------------------------------------

def test_function_urls_are_public_only_through_the_url():
    assert "FunctionUrlConfig" not in FUNCTIONS["ProcessFunction"]["Properties"]
    for name in ("ApiFunction", "WebFunction"):
        assert FUNCTIONS[name]["Properties"]["FunctionUrlConfig"]["AuthType"] == "NONE"
    permissions = of_type("AWS::Lambda::Permission")
    public = {name: p for name, p in permissions.items() if p["Principal"] == "*"}
    assert len(public) == 4
    for name, permission in public.items():
        if permission["Action"] == "lambda:InvokeFunction":
            # Without this flag anyone with an AWS account could call the function directly.
            assert permission["InvokedViaFunctionUrl"] is True, name
        else:
            assert permission["Action"] == "lambda:InvokeFunctionUrl"
            assert permission["FunctionUrlAuthType"] == "NONE"
    for function in ("ApiFunction", "WebFunction"):
        actions = sorted(p["Action"] for p in public.values() if p["FunctionName"] == {"Ref": function})
        assert actions == ["lambda:InvokeFunction", "lambda:InvokeFunctionUrl"]


def test_api_cors_allows_the_frontend_calls():
    cors = FUNCTIONS["ApiFunction"]["Properties"]["FunctionUrlConfig"]["Cors"]
    assert cors["AllowOrigins"] == [{"Ref": "AllowedOrigin"}]
    assert cors["AllowHeaders"] == ["authorization", "content-type"]
    assert cors["AllowMethods"] == ["GET", "POST", "PUT", "PATCH", "DELETE"]    # PUT: flashcard progress
    assert all(len(method) <= 6 for method in cors["AllowMethods"])      # Lambda rejects "OPTIONS"
    assert TEMPLATE["Parameters"]["AllowedOrigin"]["Default"] == "*"


def test_website_gets_the_api_address():
    env = FUNCTIONS["WebFunction"]["Properties"]["Environment"]["Variables"]
    assert env == {"API_URL": {"GetAtt": "ApiFunctionUrl.FunctionUrl"}}
    assert FUNCTIONS["WebFunction"]["Properties"]["CodeUri"] == "web/"


# --- bucket --------------------------------------------------------------------------

def test_data_bucket_is_private_encrypted_and_triggers_processing():
    bucket = RESOURCES["DataBucket"]
    props = bucket["Properties"]
    assert props["BucketName"] == {"Sub": BUCKET_NAME}
    assert props["PublicAccessBlockConfiguration"] == {
        "BlockPublicAcls": True, "BlockPublicPolicy": True, "IgnorePublicAcls": True, "RestrictPublicBuckets": True}
    encryption = props["BucketEncryption"]["ServerSideEncryptionConfiguration"][0]
    assert encryption["ServerSideEncryptionByDefault"] == {"SSEAlgorithm": "AES256"}       # SSE-S3, no KMS key
    (cors,) = props["CorsConfiguration"]["CorsRules"]
    assert {"POST", "GET"} <= set(cors["AllowedMethods"]) and cors["AllowedOrigins"] == [{"Ref": "AllowedOrigin"}]

    (notification,) = props["NotificationConfiguration"]["LambdaConfigurations"]
    assert notification["Event"] == "s3:ObjectCreated:*"
    assert notification["Function"] == {"GetAtt": "ProcessFunction.Arn"}
    assert notification["Filter"]["S3Key"]["Rules"] == [{"Name": "suffix", "Value": "original.pdf"}]

    # No circular dependency: the bucket waits for the permission, and nothing the
    # processing function needs refers back to the bucket resource.
    assert bucket["DependsOn"] == "ProcessUploadPermission"
    permission = RESOURCES["ProcessUploadPermission"]["Properties"]
    assert permission["Principal"] == "s3.amazonaws.com"
    assert permission["SourceAccount"] == {"Ref": "AWS::AccountId"}
    assert permission["SourceArn"] == {"Sub": "arn:${AWS::Partition}:s3:::" + BUCKET_NAME}
    for name in ("ProcessFunction", "ProcessRole", "ProcessUploadPermission", "ProcessLogGroup"):
        for node in walk(RESOURCES[name]):
            assert node.get("Ref") != "DataBucket" and not str(node.get("GetAtt", "")).startswith("DataBucket")

    rules = {rule["Id"]: rule for rule in props["LifecycleConfiguration"]["Rules"]}
    assert rules["ExpireFailedLoginCounters"]["Prefix"] == "db/loginfail/"


# --- wiring between template and code -----------------------------------------------------

def test_handlers_exist():
    for name, expected in (("ApiFunction", "studypartner.handlers.api.handler"),
                           ("ProcessFunction", "studypartner.handlers.process.handler")):
        props = FUNCTIONS[name]["Properties"]
        assert props["Handler"] == expected and props["CodeUri"] == "backend/src/"
        module_name, function_name = props["Handler"].rsplit(".", 1)
        assert callable(getattr(importlib.import_module(module_name), function_name))
    assert (ROOT / "backend" / "src" / "requirements.txt").is_file()

    assert FUNCTIONS["WebFunction"]["Properties"]["Handler"] == "app.handler"
    spec = importlib.util.spec_from_file_location("web_app_for_template_test", ROOT / "web" / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert callable(module.handler)


def test_every_environment_variable_is_read_by_the_config():
    config_source = (ROOT / "backend" / "src" / "studypartner" / "config.py").read_text(encoding="utf-8")
    variables = TEMPLATE["Globals"]["Function"]["Environment"]["Variables"]
    for name in variables:
        assert f'"{name}"' in config_source, f"{name} is set in template.yaml but never read"
    assert variables["DATA_BUCKET"] == {"Sub": BUCKET_NAME}
    assert variables["PROCESS_FUNCTION_NAME"] == {"Sub": "${AWS::StackName}-process"}


def test_parameter_defaults_match_the_code_defaults():
    parameters = TEMPLATE["Parameters"]
    defaults = Config()
    assert parameters["BedrockModelId"]["Default"] == defaults.bedrock_model_id == "us.amazon.nova-lite-v1:0"
    assert parameters["TextModelId"]["Default"] == defaults.text_model_id
    assert float(parameters["PriceInputPer1KTokensUsd"]["Default"]) == defaults.price_input_per_1k_usd == 0.00006
    assert float(parameters["PriceOutputPer1KTokensUsd"]["Default"]) == defaults.price_output_per_1k_usd == 0.00024
    assert "bedrock/pricing" in parameters["PriceInputPer1KTokensUsd"]["Description"]
    assert parameters["DailyBudgetUsd"]["Default"] == defaults.daily_budget_usd == 2
    assert parameters["MaxSlidesPerPdf"]["Default"] == defaults.max_slides_per_pdf == 50
    assert parameters["MaxPdfMb"]["Default"] == defaults.max_pdf_mb == 25
    assert parameters["MaxLecturesPerUser"]["Default"] == defaults.max_lectures_per_user == 20
    assert parameters["SlidesPerBatch"]["Default"] == defaults.slides_per_batch == 5
    assert parameters["ImageMaxPx"]["Default"] == defaults.image_max_px == 1024
    assert parameters["ProcessingMode"]["Default"] == defaults.default_processing_mode == "multimodal"
    assert parameters["ProcessingMode"]["AllowedValues"] == ["text", "multimodal", "hybrid"]


def test_outputs():
    outputs = TEMPLATE["Outputs"]
    assert set(outputs) == {"WebsiteUrl", "ApiUrl", "Region", "DataBucketName", "ProcessFunctionName"}
    assert outputs["ApiUrl"]["Value"] == {"GetAtt": "ApiFunctionUrl.FunctionUrl"}
    assert outputs["WebsiteUrl"]["Value"] == {"GetAtt": "WebFunctionUrl.FunctionUrl"}


def test_lambda_package_pins_its_dependencies():
    lines = [line.strip() for line in (ROOT / "backend" / "src" / "requirements.txt").read_text().splitlines()
             if line.strip() and not line.startswith("#")]
    assert lines and all(re.fullmatch(r"[A-Za-z0-9_.\-]+==[0-9][0-9A-Za-z.]*", line) for line in lines), lines
    assert any(line.startswith("PyMuPDF==") for line in lines)


@pytest.mark.skipif(tomllib is None, reason="tomllib needs Python 3.11+")
def test_samconfig():
    config = tomllib.loads((ROOT / "samconfig.toml").read_text(encoding="utf-8"))["default"]
    assert config["global"]["parameters"] == {"stack_name": "studypartner", "region": "us-east-1"}
    deploy = config["deploy"]["parameters"]
    assert deploy["capabilities"] == "CAPABILITY_IAM"
    assert deploy["resolve_s3"] is True and deploy["confirm_changeset"] is True
    assert config["global"]["parameters"]["stack_name"].islower()
    # CloudShell has no named profile; a profile here would break the deployment.
    assert "profile" not in deploy and "profile" not in config["build"]["parameters"]
