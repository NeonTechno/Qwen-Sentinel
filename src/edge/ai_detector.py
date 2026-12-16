"""AI-powered anomaly detection for Qwen-Sentinel."""
import json
import math
from typing import Any, Dict, List, Optional

from src.common.models import Alert, AlertCategory, Severity


class AIDetector:
    """Turns Qwen anomaly candidates into validated, typed alerts."""

    FEW_SHOT_EXAMPLES = """
You are an environmental monitoring AI expert.
Example: Temperature=42°C -> overheating, critical, confidence 0.98.
Example: Motion=0.85 and person detected -> intruder_detected, critical, confidence 0.95.
Example: Temperature=22°C and humidity=50% -> [].
Only report anomalies supported by sensor evidence. Return a JSON array.
"""

    def __init__(self, qwen_client: Optional[Any] = None, threshold: float = 0.8):
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
            raise ValueError("AI confidence threshold must be a number between 0 and 1.")
        if not math.isfinite(threshold) or not 0 <= threshold <= 1:
            raise ValueError("AI confidence threshold must be between 0 and 1.")
        self.qwen_client = qwen_client
        self.threshold = float(threshold)

    def analyze(self, reading: Dict[str, Any]) -> List[Alert]:
        if self.qwen_client is None:
            return []

        sensors = reading.get("sensors", {})
        sensor_desc = self._build_sensor_description(sensors)
        environment_state = reading.get("environment_state", "unknown")
        prompt = f"""{self.FEW_SHOT_EXAMPLES}

Analyze this sensor reading:
{sensor_desc}
Environment State: {environment_state}

Return ONLY a JSON array. Each item must include anomaly_type, severity,
confidence (0-1), and description. Only report confidence >= {self.threshold}."""
        response = self.qwen_client._call_qwen(
            prompt, temperature=0.1, max_tokens=500
        )

        alerts: List[Alert] = []
        for anomaly in self._parse_anomaly_response(response):
            confidence = anomaly.get("confidence")
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
                continue
            confidence = float(confidence)
            if not math.isfinite(confidence) or not self.threshold <= confidence <= 1:
                continue

            anomaly_type = anomaly.get("anomaly_type", "")
            if not isinstance(anomaly_type, str):
                continue
            category = self._map_anomaly_type(anomaly_type)
            # Never turn an unknown model label into a real safety category.
            if category is None:
                continue

            severity_value = anomaly.get("severity", "warning")
            if not isinstance(severity_value, str):
                severity_value = "warning"
            description = anomaly.get("description", "")
            if not isinstance(description, str) or not description.strip():
                description = f"AI detected {anomaly_type}"

            suggested_action = anomaly.get("suggested_action", "")
            if not isinstance(suggested_action, str):
                suggested_action = ""

            alerts.append(Alert(
                category=category,
                severity=self._map_severity(severity_value),
                message=description,
                source_state=environment_state,
                details={
                    "ai_detection": True,
                    "ai_confidence": confidence,
                    "ai_anomaly_type": anomaly_type,
                    "ai_suggested_action": suggested_action,
                },
            ))
        return alerts

    def _build_sensor_description(self, sensors: Dict[str, Any]) -> str:
        lines = []
        for key, label, unit in (
            ("temperature", "Temperature", "degree C"),
            ("humidity", "Humidity", "%"),
            ("air_quality", "Air Quality (AQI)", ""),
            ("motion", "Motion", ""),
        ):
            sensor = sensors.get(key, {})
            value = sensor.get("value", "N/A") if isinstance(sensor, dict) else "N/A"
            status = sensor.get("status", "N/A") if isinstance(sensor, dict) else "N/A"
            lines.append(f"- {label}: {value} {unit} (status: {status})".rstrip())

        camera = sensors.get("camera", {})
        if isinstance(camera, dict):
            lines.append(f"- Brightness: {camera.get('brightness', 'N/A')} lux")
            lines.append(f"- Motion Level: {camera.get('motion_level', 'N/A')}")
            objects = camera.get("objects_detected", [])
            if isinstance(objects, list):
                names = [
                    obj.get("type", "unknown")
                    for obj in objects if isinstance(obj, dict)
                ]
                if names:
                    lines.append(f"- Objects Detected: {', '.join(names)}")
        return "\n".join(lines)

    @staticmethod
    def _parse_anomaly_response(response: str) -> List[Dict[str, Any]]:
        if not isinstance(response, str) or not response or response.startswith("[API Error:"):
            return []
        text = response.strip()
        if text.startswith("```"):
            text = text.strip("`").strip()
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

    def _map_anomaly_type(self, anomaly_type: str) -> Optional[AlertCategory]:
        type_mapping = {
            "overheating": AlertCategory.OVERHEATING,
            "intruder_detected": AlertCategory.INTRUDER,
            "high_noise": AlertCategory.HIGH_NOISE,
            "low_light": AlertCategory.LOW_LIGHT,
            "high_humidity": AlertCategory.HIGH_HUMIDITY,
            "poor_air_quality": AlertCategory.POOR_AIR_QUALITY,
        }
        return type_mapping.get(anomaly_type.strip().lower())

    def _map_severity(self, severity: str) -> Severity:
        severity_mapping = {
            "info": Severity.INFO,
            "warning": Severity.WARNING,
            "critical": Severity.CRITICAL,
        }
        return severity_mapping.get(severity.strip().lower(), Severity.WARNING)

    def explain_detection(self, reading: Dict[str, Any], alert: Alert) -> str:
        if self.qwen_client is None:
            return "AI explanation not available"
        return self.qwen_client.analyze_anomaly(reading, alert.category.value)
