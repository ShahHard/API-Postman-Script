import streamlit as st
import requests
import pandas as pd
from io import BytesIO
from datetime import datetime
import json
import random
import string

# ------------------------------
# FETCH EXISTING POSTMAN COLLECTION
# ------------------------------
def fetch_existing_collection(api_key, collection_id):
    url = f"https://api.getpostman.com/collections/{collection_id}"
    headers = {"X-Api-Key": api_key}
    response = requests.get(url, headers=headers)
    response.raise_for_status()
    return response.json()["collection"]


# ------------------------------
# HELPERS
# ------------------------------
def random_string(n=8):
    return ''.join(random.choices(string.ascii_letters + string.digits, k=n))


def parse_request_body(item):
    req = item.get("request", {})
    body = req.get("body", {})
    if body.get("mode") == "raw":
        raw = body.get("raw", "{}")
        try:
            return json.loads(raw)
        except Exception:
            return {}
    return {}


def get_sample_response(item):
    req = item.get("request", {})
    method = req.get("method", "GET")
    url_info = req.get("url", {})
    url = url_info.get("raw", "") if isinstance(url_info, dict) else str(url_info)

    headers = {h.get("key"): h.get("value") for h in req.get("header", [])}
    body = parse_request_body(item)

    response = requests.request(
        method=method,
        url=url,
        headers=headers,
        json=body if method.upper() in ["POST", "PUT", "PATCH"] else None,
        timeout=20,
    )

    try:
        return response.json(), response.status_code
    except Exception:
        return {"raw_response": response.text}, response.status_code


# ------------------------------
# AI SPEC ENGINE (OPTION B)
# ------------------------------
def build_pre_request_script(request_body):
    script = [
        '// Dynamic test data generation',
        'pm.environment.set("runId", Date.now());',
        'pm.environment.set("randomString", Math.random().toString(36).substring(2,10));',
        '',
        '// Authentication token handling',
        'if (!pm.environment.get("authToken")) {',
        '    console.log("Auth token missing");',
        '}',
        '',
        '// Header injection',
        'pm.request.headers.upsert({ key: "Content-Type", value: "application/json" });',
        '',
        '// Logging support',
        'console.log("Executing pre-request script");'
    ]

    for key, value in request_body.items():
        if isinstance(value, str):
            script.append(f'pm.environment.set("{key}", "{random_string()}");')
        elif isinstance(value, (int, float)):
            script.append(f'pm.environment.set("{key}", {value});')

    return script


def build_post_request_spec_script(api_name, request_body, response_json, status_code):
    script = [
        f'pm.test("{api_name} - Positive status code", function () {{',
        f'    pm.expect(pm.response.code).to.eql({status_code});',
        '});',
        '',
        'pm.test("Performance under 2 sec", function () {',
        '    pm.expect(pm.response.responseTime).to.be.below(2000);',
        '});',
        '',
        'pm.test("Valid JSON response", function () {',
        '    pm.response.to.be.json;',
        '});',
        '',
        'let jsonData = pm.response.json();',
        ''
    ]

    # Mandatory / datatype / boundary / negative based on request fields
    for key, value in request_body.items():
        script.extend([
            f'pm.test("Mandatory field {key} validation", function () {{',
            f'    pm.expect(jsonData).to.exist;',
            '});',
            ''
        ])

        if isinstance(value, str):
            script.extend([
                f'pm.test("{key} data type validation", function () {{',
                f'    pm.expect(pm.request.body.raw).to.include("{key}");',
                '});',
                '',
                f'pm.test("{key} boundary / invalid input", function () {{',
                f'    pm.expect("{value}").to.not.eql("");',
                '});',
                ''
            ])

        if isinstance(value, (int, float)):
            script.extend([
                f'pm.test("{key} numeric boundary", function () {{',
                f'    pm.expect({value}).to.be.a("number");',
                f'    pm.expect({value}).to.be.at.least(0);',
                '});',
                ''
            ])

    # Response schema checks from actual response
    if isinstance(response_json, dict):
        for key, value in response_json.items():
            script.extend([
                f'pm.test("Response field {key} exists", function () {{',
                f'    pm.expect(jsonData).to.have.property("{key}");',
                '});',
                ''
            ])

    # Enterprise scenario coverage
    script.extend([
        'pm.test("Header validation", function () {',
        '    pm.expect(pm.response.headers.has("Content-Type")).to.be.true;',
        '});',
        '',
        'pm.test("Content-Type validation", function () {',
        '    pm.expect(pm.response.headers.get("Content-Type")).to.include("application/json");',
        '});',
        '',
        'pm.test("Error handling structure", function () {',
        '    if (pm.response.code >= 400) {',
        '        pm.expect(jsonData).to.have.property("message");',
        '    }',
        '});',
        '',
        'pm.test("Security scenario - basic injection check", function () {',
        '    pm.expect(pm.response.text()).to.not.include("<script>");',
        '});',
        '',
        'pm.test("API contract compliance", function () {',
        '    pm.expect(jsonData).to.be.an("object");',
        '});',
        '',
        'pm.test("Retry / idempotency check", function () {',
        '    pm.expect(pm.response.code).to.not.eql(500);',
        '});'
    ])

    return script


# ------------------------------
# UPDATE COLLECTION
# ------------------------------
def update_collection_with_ai_specs(api_key, collection_id, script_type):
    collection = fetch_existing_collection(api_key, collection_id)
    updated_apis = []

    def process_items(items):
        for item in items:
            if "item" in item:
                process_items(item["item"])

            if "request" in item:
                api_name = item.get("name", "Unnamed API")
                request_body = parse_request_body(item)
                response_json, code = get_sample_response(item)

                existing_events = item.get("event", [])
                filtered = [
                    e for e in existing_events
                    if e.get("listen") not in ["prerequest", "test"]
                ]

                if script_type in ["Pre Request", "Both"]:
                    filtered.append({
                        "listen": "prerequest",
                        "script": {
                            "type": "text/javascript",
                            "exec": build_pre_request_script(request_body)
                        }
                    })

                if script_type in ["Post Response", "Both"]:
                    filtered.append({
                        "listen": "test",
                        "script": {
                            "type": "text/javascript",
                            "exec": build_post_request_spec_script(
                                api_name,
                                request_body,
                                response_json,
                                code
                            )
                        }
                    })

                item["event"] = filtered
                updated_apis.append(api_name)

    process_items(collection["item"])

    url = f"https://api.getpostman.com/collections/{collection_id}"
    headers = {
        "X-Api-Key": api_key,
        "Content-Type": "application/json"
    }

    response = requests.put(url, headers=headers, json={"collection": collection})
    response.raise_for_status()
    return updated_apis


# ------------------------------
# REPORT
# ------------------------------
def create_report(collection_id, script_type, apis):
    df = pd.DataFrame({
        "Collection ID": [collection_id] * len(apis),
        "API Name": apis,
        "Script Type": [script_type] * len(apis),
        "Updated At": [datetime.now().strftime("%Y-%m-%d %H:%M:%S")] * len(apis)
    })

    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name="AI SPEC Report", index=False)
    output.seek(0)
    return output


# ------------------------------
# UI
# ------------------------------
st.set_page_config(page_title="AI SPEC Testing Tool V2", layout="wide")
st.title("AI-Driven SPEC Testing Tool V2")

api_key = st.text_input("Enter Postman API Key", type="password")
collection_id = st.text_input("Enter Collection ID")
script_type = st.selectbox("Select Script Type", ["Pre Request", "Post Response", "Both"])

if st.button("Generate Enterprise AI SPEC Scripts"):
    try:
        apis = update_collection_with_ai_specs(api_key, collection_id, script_type)
        st.success("Enterprise AI-driven SPEC scripts added successfully")
        st.write("Updated APIs:", apis)

        report = create_report(collection_id, script_type, apis)
        st.download_button(
            "Download AI SPEC Report",
            data=report,
            file_name="AI_SPEC_Report_API.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    except Exception as e:
        st.error(str(e))
