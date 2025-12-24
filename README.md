# ConsoleMe Slack Bot (LLM-ConsoleMe)

This project is a Slack bot powered by Google's Gemini model and the Model Context Protocol (MCP). It automates the generation of AWS IAM policies and provides temporary, federated access to the AWS Console. It features an approval workflow where administrators can review, modify (select roles), and approve access requests directly within Slack.

## Features

- **Natural Language to IAM Policy:** Users can request AWS permissions using natural language (e.g., "I need read-only access to S3 bucket `my-data`").
- **RAG with AWS Documentation:** Utilizes the AWS Documentation MCP server to fetch accurate and up-to-date information about AWS IAM actions and policies.
- **Temporary Console Access:** Generates magic links for one-click access to the AWS Console with the generated permissions.
- **Approval Workflow:**
  - Requests are evaluated for safety.
  - "Risky" requests (currently all requests for demonstration) are sent to a configured Admin channel.
  - Admins can view the generated JSON policy, select the target IAM Role, and Approve or Deny the request.
- **Slack Integration:** Built with `slack_bolt` using Socket Mode for easy deployment behind firewalls.

## Prerequisites

- Python 3.10+
- A Slack App with Socket Mode enabled.
- Google Gemini API Key.
- AWS Credentials (configured where the bot runs).
- `uvx` (part of `uv`) installed for running the MCP server.

## Installation

1.  **Clone the repository:**

    ```bash
    git clone <repository-url>
    cd llm-consoleme
    ```

2.  **Create a virtual environment (optional but recommended):**

    ```bash
    python -m venv venv
    source venv/bin/activate  # On Windows: venv\Scripts\activate
    ```

3.  **Install dependencies:**
    ```bash
    pip install -r requirements.txt
    ```

## Configuration

Create a `.env` file in the root directory with the following variables:

```env
# Slack Configuration
SLACK_BOT_TOKEN=xoxb-...
SLACK_APP_TOKEN=xapp-...
SLACK_ADMIN_CHANNEL_ID=C12345678  # Channel ID where approvals are sent

# Google Gemini Configuration
GOOGLE_API_KEY=AIza...
GEMINI_MODEL=gemini-3-flash-preview

# AWS Configuration (Optional if using default profile)
# AWS_ACCESS_KEY_ID=...
# AWS_SECRET_ACCESS_KEY=...
# AWS_REGION=...

# Role Configuration
AWS_BASE_ROLE_ARN=arn:aws:iam::123456789012:role/BaseDeveloperRole
```

> **Note:** The bot assumes you have `uv` installed to run `uvx awslabs.aws-documentation-mcp-server@latest`.

## Usage

1.  **Start the bot:**

    ```bash
    python bot.py
    ```

2.  **Interact in Slack:**
    - Invite the bot to a channel.
    - Mention the bot: `@ConsoleBot I need access to restart EC2 instances in us-east-1`.
    - The bot will generate a policy.
    - If approval is needed, a message will appear in the Admin channel.
    - Admins can select a role (e.g., Base Developer, SRE Admin) and click "Approve".
    - The user receives a DM with a link to the AWS Console.

## Project Structure

- `bot.py`: Main entry point. Initializes the Slack app, Gemini agent, and MCP toolkit. Handles Slack events (mentions, button clicks).
- `mcp_client.py`: Defines the `MCPToolkit` for interacting with the AWS Documentation MCP server.
- `tools.py`: Defines `UnifiedAccessToolkit` for policy processing, AWS federation logic, and approval flow management.
- `requirements.txt`: Python dependencies.

## Security Note

This bot allows generating temporary credentials. Ensure the IAM Role assumed by the bot (`Source` role) has `sts:AssumeRole` permissions for the target roles. The target roles must trust the bot's role.

**Important:** Since the bot uses Session Tags (`Tags=[{"Key": "Source", "Value": "SlackBot"}]`) when assuming a role, the **Trust Policy** of the target roles must allow the `sts:TagSession` action alongside `sts:AssumeRole`.

Example Trust Policy for Target Role:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "AWS": "arn:aws:iam::YOUR_BOT_ACCOUNT_ID:role/YourBotRole"
      },
      "Action": ["sts:AssumeRole", "sts:TagSession"]
    }
  ]
}
```
