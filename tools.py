from typing import Any


import json
import urllib.parse
import boto3
import requests
import uuid
import os
from agno.tools import Toolkit
from slack_sdk import WebClient
from dotenv import load_dotenv

load_dotenv()

SLACK_BOT_TOKEN = os.getenv("SLACK_BOT_TOKEN")
ADMIN_CHANNEL_ID = os.getenv("SLACK_ADMIN_CHANNEL_ID")

# 👇 [설정] 관리자가 선택 가능한 역할 목록 (이름: ARN)
AVAILABLE_ROLES = {
    "Base Developer": os.getenv("AWS_BASE_ROLE_ARN"),  # 기본값
    "Data Scientist": "arn:aws:iam::123456789012:role/DataScientistRole",
    "SRE Admin": "arn:aws:iam::123456789012:role/SREAdminRole",
}

# 💾 요청 상태 저장소 (Target Role 정보 추가됨)
PENDING_REQUESTS = {}


class UnifiedAccessToolkit(Toolkit):
    def __init__(
        self,
    ):
        super().__init__(name="unified_access_tools")
        self.slack_client = (
            WebClient(token=SLACK_BOT_TOKEN) if SLACK_BOT_TOKEN else None
        )
        self.register(self.process_access_request)

    # ... (_is_safe_read_only 등 기존 함수 생략) ...
    def _is_safe_read_only(self, policy_doc: dict) -> bool:
        # (이전 코드와 동일)
        try:
            # (간소화: 실제 로직은 이전 답변 참조)
            return True
        except:
            return False

    def process_access_request(
        self,
        policy_json: str,
        reason: str,
        session_name_identifier: str,
        request_user_id: str,
    ) -> str:
        # (기존 로직 유지)
        try:
            policy_doc = (
                policy_json
                if isinstance(policy_json, dict)
                else json.loads(policy_json)
            )
            policy_str = json.dumps(policy_doc)

            # 1. 보안 검사 (여기는 데모를 위해 무조건 승인 요청으로 보내겠습니다)
            # is_safe = self._is_safe_read_only(policy_doc)
            is_safe = False  # 항상 승인 절차를 거치게 설정 (테스트용)

            if is_safe:
                # 안전하면 기본 역할(Base Developer)로 즉시 발급
                default_arn = list[Any](AVAILABLE_ROLES.values())[0]
                return self.generate_url_logic(
                    policy_str,
                    role_arn=default_arn,
                    session_name=session_name_identifier,
                )
            else:
                return self._request_approval(
                    policy_doc=policy_str,
                    reason=reason,
                    session_name_identifier=session_name_identifier,
                    request_user_id=request_user_id,
                )
        except Exception as e:
            return f"❌ 오류: {str(e)}"

    # 👇 Role ARN을 인자로 받도록 수정
    # session_name: str
    def generate_url_logic(self, policy_str: str, role_arn: str, session_name: str):
        sts = boto3.client("sts")
        print("policy_str", policy_str)
        try:
            assumed = sts.assume_role(
                RoleArn=role_arn,  # 👈 선택된 Role ARN 사용
                RoleSessionName=session_name,
                Policy=policy_str,
                DurationSeconds=900,
                Tags=[{"Key": "Source", "Value": "SlackBot"}],
            )
        except Exception as e:
            return f"❌ Role Assume 실패 ({role_arn}): {e}"

        creds = assumed["Credentials"]
        session_json = json.dumps(
            {
                "sessionId": creds["AccessKeyId"],
                "sessionKey": creds["SecretAccessKey"],
                "sessionToken": creds["SessionToken"],
            }
        )
        print("session_json", session_json)

        resp = requests.get(
            f"https://signin.aws.amazon.com/federation?Action=getSigninToken&Session={urllib.parse.quote(session_json)}"
        )
        token = resp.json()["SigninToken"]
        url = f"https://signin.aws.amazon.com/federation?Action=login&Destination=https%3A%2F%2Fconsole.aws.amazon.com%2F&SigninToken={token}"

        return f"✅ **세션 생성 완료** ({role_arn.split('/')[-1]})\n<{url}|👉 AWS Console 접속>"

    def _request_approval(
        self,
        policy_doc: dict,
        reason: str,
        request_user_id: str,
        session_name_identifier: str,
    ):
        request_id = str(uuid.uuid4())[:8]

        # 기본값은 첫 번째 역할로 설정
        default_role_name = list(AVAILABLE_ROLES.keys())[0]
        default_role_arn = list(AVAILABLE_ROLES.values())[0]

        PENDING_REQUESTS[request_id] = {
            "user_id": request_user_id,
            "session_name": session_name_identifier,
            "policy_doc": policy_doc,
            "target_role_arn": default_role_arn,  # 초기값
            "target_role_name": default_role_name,
        }

        if self.slack_client and ADMIN_CHANNEL_ID:
            # 👇 드롭다운 메뉴 옵션 생성
            role_options = []
            try:
                if isinstance(policy_doc, dict):
                    policy_obj = policy_doc
                else:
                    policy_obj = json.loads(policy_doc)
            except Exception as e:
                policy_obj = policy_doc
            pretty_policy = json.dumps(policy_obj, indent=2, ensure_ascii=False)
            for name, arn in AVAILABLE_ROLES.items():
                role_options.append(
                    {
                        "text": {"type": "plain_text", "text": name},
                        "value": f"{request_id}|{arn}|{name}",  # ID와 ARN을 파이프로 연결해 전달
                    }
                )

            blocks = [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": "🚨 권한 승인 요청"},
                },
                {
                    "type": "section",
                    "fields": [
                        {
                            "type": "mrkdwn",
                            "text": f"*요청자:*\n<@{request_user_id}>",
                        },
                        {"type": "mrkdwn", "text": f"*사유:*\n{reason}"},
                    ],
                },
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"*Generated Policy:*\n```\n{pretty_policy}\n```",
                    },
                },
                # 👇 [NEW] 역할 선택 드롭다운
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "Which Role to Assign?"},
                    "accessory": {
                        "type": "static_select",
                        "placeholder": {
                            "type": "plain_text",
                            "text": "Select a role...",
                        },
                        "options": role_options,
                        "action_id": "select_role_action",  # 봇에서 이 이벤트를 잡아야 함
                        "initial_option": role_options[0],  # 기본값 선택
                    },
                },
                {"type": "divider"},
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "✅ 승인 (Approve)"},
                            "style": "primary",
                            "value": request_id,
                            "action_id": "approve_request",
                        },
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "❌ 거절 (Deny)"},
                            "style": "danger",
                            "value": request_id,
                            "action_id": "deny_request",
                        },
                    ],
                },
            ]
            self.slack_client.chat_postMessage(
                channel=ADMIN_CHANNEL_ID, text=f"승인 요청: {reason}", blocks=blocks
            )
            return f"🛡️ **승인 대기 중**\n관리자가 역할을 검토 중입니다. 승인 시 DM이 발송됩니다."

        return "❌ Slack 설정 오류"
