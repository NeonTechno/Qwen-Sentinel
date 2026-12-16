"""QwenClient: Qwen Cloud API integration for Qwen-Sentinel."""
import json
import os
from typing import Any, Dict, List, Optional

import requests


class QwenClient:
    """Client for Qwen-compatible chat completion APIs."""

    FEW_SHOT_EXAMPLES = {
        "anomaly_detection": """
You are an environmental monitoring AI expert. Follow these examples:
Example 1 - Critical Overheating:
Input: Temperature=42°C, Humidity=60%
Output: [{"anomaly_type":"overheating","severity":"critical","confidence":0.98,
"description":"Temperature 42°C exceeds critical threshold of 38°C",
"suggested_action":"Activate emergency cooling systems immediately"}]
Example 2 - Intruder:
Input: Motion=0.85, Objects=[person]
Output: [{"anomaly_type":"intruder_detected","severity":"critical","confidence":0.95,
"description":"Person detected with motion level 0.85",
"suggested_action":"Review security camera footage"}]
Example 3 - No Anomalies:
Input: Temperature=22°C
Output: []
Only report anomalies supported by the supplied sensor evidence.
"""
    }

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: str = "https://api.qwen.ai/v1",
        model: str = "qwen-plus",
        timeout: float = 30.0,
    ) -> None:
        self.api_key = api_key or os.getenv("Qwen_Cloud_API")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self._validate_api_key()

    def _validate_api_key(self) -> None:
        if not self.api_key:
            raise ValueError(
                "Qwen API key required. Set Qwen_Cloud_API or pass api_key."
            )

    @staticmethod
    def _as_dict(item: Any) -> Dict[str, Any]:
        """Normalize Alert dataclasses and mappings for prompt construction."""
        if isinstance(item, dict):
            return item
        to_dict = getattr(item, "to_dict", None)
        if callable(to_dict):
            result = to_dict()
            if isinstance(result, dict):
                return result
        return {"message": str(item)}

    def generate_summary(self, sensor_data: Dict[str, Any], alerts: List[Any]) -> str:
        normalized = [self._as_dict(alert) for alert in alerts]
        alert_str = "No active alerts" if not normalized else "\n".join(
            f"- [{str(a.get('severity', 'unknown')).upper()}] "
            f"{a.get('category', 'unknown')}: {a.get('message', '')}"
            for a in normalized
        )
        prompt = f"""You are an environmental monitoring AI. Analyze this data:

Sensor Data:
{json.dumps(sensor_data, indent=2)}

Active Alerts:
{alert_str}

Provide a concise, evidence-based 2-3 sentence professional summary.
Do not invent sensor readings or claim an action has been performed."""
        return self._call_qwen(prompt, temperature=0.3, max_tokens=300)

    def detect_anomalies(self, reading: Dict[str, Any]) -> List[Dict[str, Any]]:
        sensor_desc = self._build_sensor_description(reading.get("sensors", {}))
        prompt = f"""{self.FEW_SHOT_EXAMPLES['anomaly_detection']}

Analyze this sensor reading:
{sensor_desc}

Return ONLY a JSON array of anomalies, or [] when there are none."""
        return self._parse_json_array(
            self._call_qwen(prompt, temperature=0.1, max_tokens=500)
        )

    def suggest_actions(self, alerts: List[Any]) -> List[Dict[str, Any]]:
        if not alerts:
            return []
        normalized = [self._as_dict(alert) for alert in alerts]
        alert_str = "\n".join(
            f"- {a.get('message', 'Unspecified alert')}" for a in normalized
        )
        prompt = f"""You are a facility management assistant. For these alerts:
{alert_str}

Suggest 1-3 proportionate remediation actions as a JSON array:
[{{"action":"...","priority":"high/medium/low","description":"..."}}]
Return ONLY valid JSON. Do not claim actions have been executed."""
        return self._parse_json_array(
            self._call_qwen(prompt, temperature=0.2, max_tokens=400)
        )

    def analyze_anomaly(self, reading: Dict[str, Any], anomaly_type: str) -> str:
        prompt = f"""Explain why this sensor reading may indicate {anomaly_type}:
{json.dumps(reading, indent=2)}

Distinguish observed evidence from possible explanations. Provide a concise
technical explanation and do not infer facts absent from the reading."""
        return self._call_qwen(prompt, temperature=0.3, max_tokens=400)

    def _build_sensor_description(self, sensors: Dict[str, Any]) -> str:
        lines = []
        for key, label, unit in (
            ("temperature", "Temperature", "degree C"),
            ("humidity", "Humidity", "%"),
            ("air_quality", "Air Quality (AQI)", ""),
            ("motion", "Motion", ""),
        ):
            value = sensors.get(key, {}).get("value", "N/A")
            lines.append(f"- {label}: {value} {unit}".rstrip())
        return "\n".join(lines)

    def _call_qwen(
        self, prompt: str, temperature: float = 0.2, max_tokens: int = 400
    ) -> str:
        self._validate_api_key()
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        try:
            response = requests.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=self.timeout,
            )
            response.raise_for_status()
            result = response.json()
            choices = result.get("choices", [])
            if choices:
                return choices[0].get("message", {}).get("content", "") or ""
            raise ValueError("Qwen API response did not contain any choices.")
        except requests.RequestException as exc:
            return f"[API Error: {exc}]"
        except (ValueError, KeyError, TypeError) as exc:
            return f"[API Error: Invalid response: {exc}]"
        except Exception as exc:
            return f"[API Error: {exc}]"

    @staticmethod
    def _parse_json_array(response: str) -> List[Dict[str, Any]]:
        if not response or response.startswith("[API Error:"):
            return []
        text = response.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:].strip()
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            start, end = text.find("["), text.rfind("]") + 1
            if start < 0 or end <= start:
                return []
            try:
                parsed = json.loads(text[start:end])
            except json.JSONDecodeError:
                return []
        if not isinstance(parsed, list):
            return []
        return [item for item in parsed if isinstance(item, dict)]

    def check_connection(self) -> bool:
        response = self._call_qwen(
            "Reply with the exact word successful.",
            temperature=0.0,
            max_tokens=10,
        )
        return not response.startswith("[API Error:") and "successful" in response.lower()
