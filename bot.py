import os
import json
import re
from dotenv import load_dotenv
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from agno.agent import Agent
from agno.models.google import Gemini
from mcp_client import MCPToolkit
from tools import UnifiedAccessToolkit, PENDING_REQUESTS

load_dotenv()

app = App(token=os.getenv("SLACK_BOT_TOKEN"))

# --- 1. AWS Documentation MCP (RAG) ---
# npx로 공식 서버 실행
docs_mcp_tool = MCPToolkit(
    name="aws_docs_server",
    command="uvx",
    args=["awslabs.aws-documentation-mcp-server@latest"],
    env={
        "FASTMCP_LOG_LEVEL": "ERROR",
        "AWS_DOCUMENTATION_PARTITION": "aws",
        "MCP_USER_AGENT": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    },
)

# 사용자별 Context가 담긴 Toolkit 생성
scoped_toolkit = UnifiedAccessToolkit()

# Gemini Agent 설정
agent = Agent(
    model=Gemini(id=os.getenv("GEMINI_MODEL"), api_key=os.getenv("GOOGLE_API_KEY")),
    description="AWS Policy Generator",
    instructions=[
        "1. **[필수]** 정확한 IAM Policy JSON을 작성하세요. 이때 JSON은 pretty print 된 형태로 작성하세요.",
        "2. S3 관련 정책을 만들때에는 ListAllMyBuckets,ListBucket,GetObject 권한을 주세요. GetObject 권한은 항상 특정 bucket의 prefix를 지정해줘야 합니다. ListBucket은 condition을 줄 필요가 없습니다.",
        "3. Lambda 관련 권한은 무조건 InvokeFunction 권한만 줄 수 있습니다. 또한, InvokeFunction 권한은 항상 특정 Lambda 함수들 대해 줄 수 있어야 합니다.",
        "4. 마지막 response.content에는 IAM Policy JSON을 반환하지 말아주세요.",
        "5. 작성된 JSON을 `process_access_request` 도구로 전달하세요.",
        "6. 보안 판단은 하지 마세요.",
        "7. Slack 링크 포맷(`<url|text>`)을 사용하세요.",
    ],
    # tools=[docs_mcp_tool, scoped_toolkit],
    tools=[scoped_toolkit],
    markdown=True,
)


# --- 2. 멘션 핸들러 ---
@app.event("app_mention")
def handle_mention(event, say, client):
    user_text = re.sub(r"<@.*?>", "", event["text"]).strip()
    print(event)
    user_id = event["user"]
    channel = event["channel"]
    ts = event["ts"]

    # 사용자 정보를 가져와서 Audit용 SessionName 생성 (예: alice_kim)
    try:
        user_info = client.users_info(user=user_id)
        real_name = user_info["user"]["name"]
        safe_name = re.sub(r"[^a-zA-Z0-9_+=,.@-]", "_", real_name)
    except:
        safe_name = user_id

    # 처리 중 이모지
    client.reactions_add(channel=channel, name="thinking_face", timestamp=ts)

    try:
        prompt = f"request_prompt: {user_text}\nuser_id: {user_id}\nchannel: {channel}"
        response = agent.run(prompt)
        say(text=response.content, thread_ts=ts)
        client.reactions_remove(channel=channel, name="thinking_face", timestamp=ts)
        client.reactions_add(channel=channel, name="white_check_mark", timestamp=ts)
    except Exception as e:
        say(f"❌ 에러: {str(e)}", thread_ts=ts)
        client.reactions_remove(channel=channel, name="thinking_face", timestamp=ts)
        client.reactions_add(channel=channel, name="x", timestamp=ts)


@app.action("select_role_action")
def handle_select_role(event, say, client):
    request_id = event["actions"][0]["value"]
    target_role_arn = event["actions"][0]["selected_option"]["value"].split("|")[1]
    req_data = PENDING_REQUESTS.get(request_id)
    if not req_data:
        client.chat_postMessage(
            channel=event["channel"]["id"], text="❌ 만료된 요청입니다."
        )
        return
    req_data["target_role_arn"] = target_role_arn
    PENDING_REQUESTS[request_id] = req_data
    # client.chat_postMessage(channel=event["channel"]["id"], text="✅ 역할이 선택되었습니다.")


# --- 3. 승인 버튼 핸들러 (Callback) ---
@app.action("approve_request")
def handle_approval(ack, body, client):
    ack()
    request_id = body["actions"][0]["value"]
    admin_user = body["user"]["id"]

    req_data = PENDING_REQUESTS.get(request_id)
    if not req_data:
        client.chat_postMessage(
            channel=body["channel"]["id"], text="❌ 만료된 요청입니다."
        )
        return

    # URL 생성 (승인된 SessionName 사용)
    toolkit = UnifiedAccessToolkit()
    # 승인자 정보를 세션 이름에 포함할 수도 있음 (예: User_ApprovedBy_Admin)
    result_msg = toolkit.generate_url_logic(
        policy_str=json.dumps(json.loads(req_data["policy_doc"])),
        role_arn=req_data["target_role_arn"],
        session_name=req_data["session_name"],
    )

    # 요청자에게 DM 발송
    print(req_data)
    try:
        client.chat_postMessage(
            channel=req_data["user_id"],
            text=f"🎉 **관리자(<@{admin_user}>) 승인 완료!**\n{result_msg}",
        )
    except:
        pass

    # 관리자 메시지 업데이트
    blocks = body["message"]["blocks"]
    blocks.pop()  # 버튼 제거
    blocks.append(
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"✅ <@{admin_user}> 님에 의해 **승인되었습니다.**",
            },
        }
    )

    client.chat_update(
        channel=body["channel"]["id"], ts=body["message"]["ts"], blocks=blocks
    )
    del PENDING_REQUESTS[request_id]


# --- 4. 거절 버튼 핸들러 ---
@app.action("deny_request")
def handle_denial(ack, body, client):
    ack()
    request_id = body["actions"][0]["value"]
    admin_user = body["user"]["id"]

    req_data = PENDING_REQUESTS.get(request_id)
    if req_data:
        client.chat_postMessage(
            channel=req_data["user_id"],
            text=f"🚫 요청이 관리자에 의해 **거절되었습니다.**",
        )
        del PENDING_REQUESTS[request_id]

    blocks = body["message"]["blocks"]
    blocks.pop()
    blocks.append(
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"❌ <@{admin_user}> 님에 의해 **거절되었습니다.**",
            },
        }
    )

    client.chat_update(
        channel=body["channel"]["id"], ts=body["message"]["ts"], blocks=blocks
    )


if __name__ == "__main__":
    print("⚡️ ConsoleMe Slack Bot is running...")
    SocketModeHandler(app, os.getenv("SLACK_APP_TOKEN")).start()
