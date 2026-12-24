"""Idempotent CLI seed for the Checkpoint 4A labelled demo starter catalogue (168 products).

Run explicitly:
    python -m app.modules.discovery.seed

STRICT DATA INTEGRITY POLICY:
- Every seeded Product and ProductVariant sets `is_demo_seed=True`.
- Uses real, identifiable engineering products with omitted unverified identifiers.
- ZERO invented MPNs, ISBNs, GTINs, or unverified numeric specs.
- ZERO fabricated offers, prices, stock counts, ratings, or price_history rows.
- Product identity remains decoupled from college-specific curriculum tables.
- All baseline `provider_configs` rows default to `is_enabled=False` with zero secrets stored.
"""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as _models  # noqa: F401 - register all 56 ORM mappers
from app.core.database import async_session_factory, engine
from app.modules.discovery.identity import compute_sku_fingerprint, normalize_differentiators, slugify
from app.modules.discovery.models import Brand, Product, ProductCategory, ProductVariant
from app.modules.pricing.models import ProviderConfig

DEFAULT_PROVIDER_CONFIGS: list[dict[str, Any]] = [
    {
        "provider_key": "digikey_v4",
        "display_name": "Digi-Key Product Information API v4",
        "provider_tier": "tier1_free",
        "source_type": "official_api",
        "is_enabled": False,
        "requires_paid_approval": False,
        "credentials_env_prefix": "DIGIKEY_",
        "base_url": "https://api.digikey.com",
        "allowed_hosts": ["api.digikey.com"],
        "rpm_limit": 120,
        "daily_quota_limit": 1000,
        "live_ttl_minutes": 15,
        "sync_interval_minutes": 720,
    },
    {
        "provider_key": "mouser_in",
        "display_name": "Mouser Electronics Search API (India)",
        "provider_tier": "tier1_free",
        "source_type": "official_api",
        "is_enabled": False,
        "requires_paid_approval": False,
        "credentials_env_prefix": "MOUSER_",
        "base_url": "https://api.mouser.com",
        "allowed_hosts": ["api.mouser.com"],
        "rpm_limit": 30,
        "daily_quota_limit": 1000,
        "live_ttl_minutes": 15,
        "sync_interval_minutes": 720,
    },
    {
        "provider_key": "element14_in",
        "display_name": "Element14 / Farnell India Partner API",
        "provider_tier": "tier1_free",
        "source_type": "official_api",
        "is_enabled": False,
        "requires_paid_approval": False,
        "credentials_env_prefix": "ELEMENT14_",
        "base_url": "https://api.element14.com",
        "allowed_hosts": ["api.element14.com"],
        "rpm_limit": 10,
        "daily_quota_limit": 500,
        "live_ttl_minutes": 15,
        "sync_interval_minutes": 1440,
    },
    {
        "provider_key": "open_library",
        "display_name": "Open Library Metadata API",
        "provider_tier": "tier1_free",
        "source_type": "open_library",
        "is_enabled": False,
        "requires_paid_approval": False,
        "credentials_env_prefix": None,
        "base_url": "https://openlibrary.org",
        "allowed_hosts": ["openlibrary.org", "covers.openlibrary.org"],
        "rpm_limit": 60,
        "daily_quota_limit": None,
        "live_ttl_minutes": 0,
        "sync_interval_minutes": None,
    },
    {
        "provider_key": "partner_csv",
        "display_name": "Authorized Campus Store / Partner Feed",
        "provider_tier": "tier1_free",
        "source_type": "campus_store_feed",
        "is_enabled": False,
        "requires_paid_approval": False,
        "credentials_env_prefix": None,
        "base_url": None,
        "allowed_hosts": [],
        "rpm_limit": None,
        "daily_quota_limit": None,
        "live_ttl_minutes": 0,
        "sync_interval_minutes": None,
    },
    {
        "provider_key": "community_report",
        "display_name": "Verified Student Community Price Report",
        "provider_tier": "tier1_free",
        "source_type": "community_verified",
        "is_enabled": False,
        "requires_paid_approval": False,
        "credentials_env_prefix": None,
        "base_url": None,
        "allowed_hosts": [],
        "rpm_limit": 5,
        "daily_quota_limit": None,
        "live_ttl_minutes": 0,
        "sync_interval_minutes": None,
    },
    {
        "provider_key": "amazon_creators",
        "display_name": "Amazon India Creators API (Approval-Gated)",
        "provider_tier": "tier2_affiliate",
        "source_type": "affiliate_feed",
        "is_enabled": False,
        "requires_paid_approval": False,
        "credentials_env_prefix": "AMAZON_CREATORS_",
        "base_url": None,
        "allowed_hosts": [],
        "rpm_limit": 60,
        "daily_quota_limit": 8640,
        "live_ttl_minutes": 15,
        "sync_interval_minutes": 720,
    },
    {
        "provider_key": "flipkart_affiliate",
        "display_name": "Flipkart Affiliate API 1.0 (Approval-Gated)",
        "provider_tier": "tier2_affiliate",
        "source_type": "affiliate_feed",
        "is_enabled": False,
        "requires_paid_approval": False,
        "credentials_env_prefix": "FLIPKART_AFF_",
        "base_url": "https://affiliate-api.flipkart.net",
        "allowed_hosts": ["affiliate-api.flipkart.net"],
        "rpm_limit": 60,
        "daily_quota_limit": None,
        "live_ttl_minutes": 15,
        "sync_interval_minutes": 720,
    },
    {
        "provider_key": "affiliate_network",
        "display_name": "Admitad / Cuelinks Affiliate Network Feeds",
        "provider_tier": "tier2_affiliate",
        "source_type": "affiliate_feed",
        "is_enabled": False,
        "requires_paid_approval": False,
        "credentials_env_prefix": "AFFNET_",
        "base_url": None,
        "allowed_hosts": [],
        "rpm_limit": None,
        "daily_quota_limit": None,
        "live_ttl_minutes": 0,
        "sync_interval_minutes": 1440,
    },
    {
        "provider_key": "serpapi_shopping",
        "display_name": "SerpApi Google Shopping (Optional Paid)",
        "provider_tier": "tier3_paid",
        "source_type": "affiliate_feed",
        "is_enabled": False,
        "requires_paid_approval": True,
        "credentials_env_prefix": "SERPAPI_",
        "base_url": "https://serpapi.com",
        "allowed_hosts": ["serpapi.com"],
        "rpm_limit": 20,
        "daily_quota_limit": 100,
        "live_ttl_minutes": 0,
        "sync_interval_minutes": None,
    },
    {
        "provider_key": "keepa_amazon",
        "display_name": "Keepa API Amazon.in (Optional Paid)",
        "provider_tier": "tier3_paid",
        "source_type": "official_api",
        "is_enabled": False,
        "requires_paid_approval": True,
        "credentials_env_prefix": "KEEPA_",
        "base_url": "https://api.keepa.com",
        "allowed_hosts": ["api.keepa.com"],
        "rpm_limit": 20,
        "daily_quota_limit": 500,
        "live_ttl_minutes": 15,
        "sync_interval_minutes": None,
    },
]

DEMO_CATEGORIES: list[dict[str, Any]] = [
    {
        "slug": "microcontrollers-dev-boards",
        "name": "Microcontrollers & Dev Boards",
        "spec_schema_json": {"fields": ["architecture", "voltage", "flash_mb"]},
    },
    {
        "slug": "sensors-modules",
        "name": "Sensors & Modules",
        "spec_schema_json": {"fields": ["interface", "voltage", "range"]},
    },
    {
        "slug": "circuit-prototyping",
        "name": "Circuit Prototyping & Accessories",
        "spec_schema_json": {"fields": ["tie_points", "length_cm", "gauge"]},
    },
    {
        "slug": "robotics-actuators",
        "name": "Robotics & Actuators",
        "spec_schema_json": {"fields": ["voltage", "torque", "type"]},
    },
    {
        "slug": "test-measurement",
        "name": "Test & Measurement",
        "spec_schema_json": {"fields": ["true_rms", "safety_rating", "counts"]},
    },
    {
        "slug": "soldering-rework",
        "name": "Soldering & Rework",
        "spec_schema_json": {"fields": ["wattage_w", "temperature_range", "tip_type"]},
    },
    {
        "slug": "mechanical-drafting-tools",
        "name": "Mechanical & Drafting Tools",
        "spec_schema_json": {"fields": ["jaw_mm", "material", "resolution"]},
    },
    {
        "slug": "lab-safety-ppe",
        "name": "Lab Safety & PPE",
        "spec_schema_json": {"fields": ["material", "standard", "size"]},
    },
    {
        "slug": "scientific-calculators",
        "name": "Scientific Calculators",
        "spec_schema_json": {"fields": ["programmable", "power", "model_suffix"]},
    },
    {
        "slug": "engineering-textbooks",
        "name": "Engineering Textbooks",
        "spec_schema_json": {"fields": ["edition", "binding", "print_region"]},
    },
    {
        "slug": "laptops-workstations",
        "name": "Laptops & Workstations",
        "spec_schema_json": {"fields": ["cpu", "ram_gb", "storage_gb", "gpu", "display_inches", "os"]},
    },
    {
        "slug": "3d-printing-materials",
        "name": "3D Printing Materials & Parts",
        "spec_schema_json": {"fields": ["material", "diameter_mm", "weight_kg"]},
    },
]

# Compact tuple spec: (category_slug, brand, title, _legacy_unused_slot, description, variants)
# Verified model numbers are governed exclusively by VERIFIED_VARIANT_MODEL_NUMBERS (F-04).
# Each variant tuple: (variant_label, differentiators, region_code)
# NOTE: Zero unverified MPNs, ISBNs, GTINs, prices, or offers are invented.
_VarSpec = tuple[str, dict[str, Any], str]
_ProdSpec = tuple[str, str, str, str | None, str, list[_VarSpec]]


def _std(label: str = "Standard", diffs: dict[str, Any] | None = None, region: str = "IN") -> list[_VarSpec]:
    return [(label, diffs or {}, region)]


DEMO_PRODUCTS: list[_ProdSpec] = [
    # --- 1. microcontrollers-dev-boards (16) ---
    (
        "microcontrollers-dev-boards",
        "Arduino",
        "Arduino Uno R3",
        "UNO-R3",
        "ATmega328P-based educational microcontroller development board.",
        _std("Rev 3 DIP", {"revision": "r3", "package": "dip"}),
    ),
    (
        "microcontrollers-dev-boards",
        "Arduino",
        "Arduino Uno R4 Minima",
        "UNO-R4-MINIMA",
        "Renesas RA4M1 32-bit development board in the Uno form factor.",
        _std("Standard", {"revision": "r4-minima"}),
    ),
    (
        "microcontrollers-dev-boards",
        "Arduino",
        "Arduino Uno R4 WiFi",
        "UNO-R4-WIFI",
        "Uno R4 development board with onboard ESP32-S3 Wi-Fi/BLE module.",
        _std("Standard", {"revision": "r4-wifi"}),
    ),
    (
        "microcontrollers-dev-boards",
        "Arduino",
        "Arduino Mega 2560 Rev3",
        "MEGA-2560-R3",
        "High-I/O ATmega2560 microcontroller board for robotics and labs.",
        _std("Rev 3", {"revision": "r3"}),
    ),
    (
        "microcontrollers-dev-boards",
        "Arduino",
        "Arduino Nano",
        "NANO",
        "Compact breadboard-friendly ATmega328 microcontroller board.",
        _std("Standard"),
    ),
    (
        "microcontrollers-dev-boards",
        "Arduino",
        "Arduino Nano Every",
        "NANO-EVERY",
        "Compact ATmega4809 development board.",
        _std("Standard"),
    ),
    (
        "microcontrollers-dev-boards",
        "Arduino",
        "Arduino Leonardo",
        "LEONARDO",
        "ATmega32u4 development board with native USB HID support.",
        _std("Standard"),
    ),
    (
        "microcontrollers-dev-boards",
        "Espressif",
        "ESP32-DevKitC Development Board",
        "ESP32-WROOM-32E",
        "Dual-core Wi-Fi and Bluetooth IoT development board.",
        [("4MB Flash", {"flash_mb": "4MB"}, "IN"), ("16MB Flash", {"flash_mb": "16MB"}, "IN")],
    ),
    (
        "microcontrollers-dev-boards",
        "Espressif",
        "ESP32-S3-DevKitC-1",
        "ESP32-S3-DEVKITC-1",
        "ESP32-S3 development board supporting AI acceleration and USB OTG.",
        _std("Standard"),
    ),
    (
        "microcontrollers-dev-boards",
        "Espressif",
        "ESP32-C3-DevKitM-1",
        "ESP32-C3-DEVKITM-1",
        "RISC-V single-core Wi-Fi/BLE IoT development board.",
        _std("Standard"),
    ),
    (
        "microcontrollers-dev-boards",
        "Espressif",
        "NodeMCU ESP8266 Dev Board",
        "ESP8266-12E",
        "Low-cost Wi-Fi microcontroller board widely used in student IoT labs.",
        _std("Standard"),
    ),
    (
        "microcontrollers-dev-boards",
        "Raspberry Pi",
        "Raspberry Pi 4 Model B",
        "RPI4-B",
        "Single-board computer for embedded Linux and edge computing labs.",
        [("4GB RAM", {"ram_gb": "4GB"}, "IN"), ("8GB RAM", {"ram_gb": "8GB"}, "IN")],
    ),
    (
        "microcontrollers-dev-boards",
        "Raspberry Pi",
        "Raspberry Pi 5",
        "RPI5",
        "Next-generation Raspberry Pi single-board computer.",
        [("4GB RAM", {"ram_gb": "4GB"}, "IN"), ("8GB RAM", {"ram_gb": "8GB"}, "IN")],
    ),
    (
        "microcontrollers-dev-boards",
        "Raspberry Pi",
        "Raspberry Pi Pico",
        "RP2040-PICO",
        "Dual-core ARM Cortex-M0+ microcontroller board.",
        _std("Standard"),
    ),
    (
        "microcontrollers-dev-boards",
        "Raspberry Pi",
        "Raspberry Pi Pico W",
        "RP2040-PICO-W",
        "RP2040 microcontroller board with wireless connectivity.",
        _std("Standard"),
    ),
    (
        "microcontrollers-dev-boards",
        "STMicroelectronics",
        "STM32F103C8T6 Blue Pill Dev Board",
        "STM32F103C8T6",
        "ARM Cortex-M3 32-bit microcontroller breakout board.",
        _std("Standard"),
    ),
    # --- 2. sensors-modules (18) ---
    (
        "sensors-modules",
        "Generic",
        "HC-SR04 Ultrasonic Distance Sensor",
        "HC-SR04",
        "Non-contact ultrasonic ranging sensor module for robotics projects.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Generic",
        "DHT11 Temperature and Humidity Sensor",
        "DHT11",
        "Basic digital temperature and relative humidity sensor module.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Generic",
        "DHT22 AM2302 Temperature and Humidity Sensor",
        "DHT22",
        "Higher-accuracy digital temperature and humidity sensor.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Bosch Sensortec",
        "BME280 Environmental Sensor Module",
        "BME280",
        "Integrated pressure, temperature, and humidity sensor breakout.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Bosch Sensortec",
        "BMP280 Barometric Pressure Sensor",
        "BMP280",
        "Digital pressure and temperature sensor breakout module.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "InvenSense",
        "MPU-6050 6-Axis Accelerometer & Gyroscope",
        "MPU-6050",
        "I2C 6-DOF inertial measurement unit breakout module.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Generic",
        "HC-SR501 PIR Motion Sensor",
        "HC-SR501",
        "Passive infrared motion detection module.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Generic",
        "MQ-2 Gas & Smoke Sensor Module",
        "MQ-2",
        "Analog/digital gas sensing breakout for safety prototypes.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Generic",
        "MQ-135 Air Quality Sensor Module",
        "MQ-135",
        "Air quality gas sensor module for environmental projects.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Generic",
        "DS18B20 Waterproof Temperature Probe",
        "DS18B20",
        "1-Wire digital temperature sensor probe.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Texas Instruments",
        "LM35 Analog Temperature Sensor",
        "LM35",
        "Precision centigrade analog temperature sensor IC.",
        _std("TO-92", {"package": "to-92"}),
    ),
    (
        "sensors-modules",
        "Generic",
        "BH1750 Ambient Light Sensor Module",
        "BH1750",
        "I2C digital ambient light intensity breakout.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Generic",
        "VL53L0X Time-of-Flight Laser Distance Sensor",
        "VL53L0X",
        "Compact optical distance sensor breakout module.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Generic",
        "RC522 RFID Reader/Writer Module",
        "MFRC522",
        "13.56 MHz SPI RFID reader module with card/tag.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Generic",
        "NEO-6M GPS Receiver Module",
        "NEO-6M",
        "UART GPS module with ceramic antenna for tracking labs.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Generic",
        "ACS712 Hall-Effect Current Sensor Module",
        "ACS712",
        "Linear current sensing breakout module.",
        [("5A Variant", {"model_suffix": "05b"}, "IN"), ("20A Variant", {"model_suffix": "20a"}, "IN")],
    ),
    (
        "sensors-modules",
        "Generic",
        "MAX30102 Pulse Oximeter Sensor Module",
        "MAX30102",
        "Optical heart-rate and SpO2 breakout for biomedical projects.",
        _std("Standard"),
    ),
    (
        "sensors-modules",
        "Generic",
        "DS3231 Real-Time Clock Module",
        "DS3231",
        "Temperature-compensated I2C real-time clock breakout.",
        _std("Standard"),
    ),
    # --- 3. circuit-prototyping (12) ---
    (
        "circuit-prototyping",
        "Generic",
        "MB-102 830-Point Solderless Breadboard",
        "MB-102",
        "Standard full-size breadboard with power rails.",
        _std("830 Tie Points"),
    ),
    (
        "circuit-prototyping",
        "Generic",
        "400-Point Mini Solderless Breadboard",
        None,
        "Half-size prototyping breadboard for compact circuits.",
        _std("400 Tie Points"),
    ),
    (
        "circuit-prototyping",
        "Generic",
        "Dupont Jumper Wire Assortment Pack",
        None,
        "Male-to-Male, Male-to-Female, and Female-to-Female breadboard leads.",
        _std("M-M / M-F / F-F"),
    ),
    (
        "circuit-prototyping",
        "Generic",
        "16x2 Character LCD Module with I2C Backpack",
        "HD44780-I2C",
        "Alphanumeric LCD display with PCF8574 I2C adapter.",
        _std("Standard"),
    ),
    (
        "circuit-prototyping",
        "Generic",
        "0.96-Inch I2C OLED Display Module",
        "SSD1306",
        "Monochrome OLED breakout module for embedded UI.",
        _std("Standard"),
    ),
    (
        "circuit-prototyping",
        "Generic",
        "4x4 Matrix Membrane Keypad",
        None,
        "16-key tactile membrane keypad for microcontroller input.",
        _std("Standard"),
    ),
    (
        "circuit-prototyping",
        "Generic",
        "1/4W Carbon Film Resistor Assortment Kit",
        None,
        "Common lab resistance values assortment for electronics coursework.",
        _std("Assortment"),
    ),
    (
        "circuit-prototyping",
        "Generic",
        "Ceramic & Electrolytic Capacitor Assortment Kit",
        None,
        "Standard decoupling and timing capacitor kit.",
        _std("Assortment"),
    ),
    (
        "circuit-prototyping",
        "Texas Instruments",
        "LM7805 Linear Voltage Regulator IC",
        "LM7805",
        "Fixed 5V positive linear voltage regulator.",
        _std("TO-220", {"package": "to-220", "voltage": "5v"}),
    ),
    (
        "circuit-prototyping",
        "Texas Instruments",
        "NE555 Precision Timer IC",
        "NE555",
        "Classic analog timer IC used in first-year electronics labs.",
        _std("DIP-8", {"package": "dip-8"}),
    ),
    (
        "circuit-prototyping",
        "Texas Instruments",
        "LM358 Dual Operational Amplifier IC",
        "LM358",
        "Dual general-purpose op-amp IC in DIP package.",
        _std("DIP-8", {"package": "dip-8"}),
    ),
    (
        "circuit-prototyping",
        "Generic",
        "5V 2A Breadboard Power Supply Module",
        "MB102-PSU",
        "Dual 3.3V/5V regulated breadboard power rail module.",
        _std("Standard"),
    ),
    # --- 4. robotics-actuators (14) ---
    (
        "robotics-actuators",
        "TowerPro",
        "SG90 Micro Servo Motor",
        "SG90",
        "Lightweight 9g plastic-gear micro servo for robotics labs.",
        _std("Standard"),
    ),
    (
        "robotics-actuators",
        "TowerPro",
        "MG996R Metal Gear Servo Motor",
        "MG996R",
        "High-torque metal-gear servo motor for robotic arms.",
        _std("Standard"),
    ),
    (
        "robotics-actuators",
        "Generic",
        "28BYJ-48 Stepper Motor with ULN2003 Driver",
        "28BYJ-48",
        "5V unipolar geared stepper motor with driver board.",
        _std("Standard"),
    ),
    (
        "robotics-actuators",
        "Generic",
        "NEMA 17 Bipolar Stepper Motor",
        "NEMA17",
        "Standard stepper motor frame for CNC and 3D printer projects.",
        _std("Standard"),
    ),
    (
        "robotics-actuators",
        "STMicroelectronics",
        "L298N Dual H-Bridge Motor Driver Module",
        "L298N",
        "Dual DC/stepper motor driver breakout board.",
        _std("Standard"),
    ),
    (
        "robotics-actuators",
        "Texas Instruments",
        "DRV8825 Stepper Motor Driver Carrier",
        "DRV8825",
        "Microstepping bipolar stepper driver breakout.",
        _std("Standard"),
    ),
    (
        "robotics-actuators",
        "Pololu",
        "A4988 Stepper Motor Driver Carrier",
        "A4988",
        "Compact microstepping stepper motor driver module.",
        _std("Standard"),
    ),
    (
        "robotics-actuators",
        "Generic",
        "L293D Motor Driver IC",
        "L293D",
        "Quadruple half-H driver IC for small DC motors.",
        _std("DIP-16", {"package": "dip-16"}),
    ),
    (
        "robotics-actuators",
        "Generic",
        "2WD Smart Robot Car Acrylic Chassis Kit",
        None,
        "Student rover chassis with geared BO motors and wheels.",
        _std("2WD Kit"),
    ),
    (
        "robotics-actuators",
        "Generic",
        "4WD Smart Robot Car Chassis Kit",
        None,
        "Four-wheel educational robotics platform chassis.",
        _std("4WD Kit"),
    ),
    (
        "robotics-actuators",
        "Generic",
        "BO Geared DC Motor with Wheel",
        None,
        "Lightweight plastic-geared motor for line followers.",
        _std("Standard"),
    ),
    (
        "robotics-actuators",
        "Generic",
        "5V 4-Channel Relay Module",
        None,
        "Opto-isolated relay board for switching loads in labs.",
        _std("4-Channel"),
    ),
    (
        "robotics-actuators",
        "Generic",
        "18650 Battery Holder (2-Cell Series)",
        None,
        "Series battery tray for portable robot prototypes.",
        _std("2-Cell"),
    ),
    (
        "robotics-actuators",
        "Generic",
        "LM2596 DC-DC Buck Converter Module",
        "LM2596",
        "Adjustable step-down switching voltage regulator module.",
        _std("Standard"),
    ),
    # --- 5. test-measurement (15) ---
    (
        "test-measurement",
        "Fluke",
        "Fluke 101 Digital Multimeter",
        "101",
        "Pocket-sized digital multimeter for basic electrical diagnostics.",
        _std("Standard"),
    ),
    (
        "test-measurement",
        "Fluke",
        "Fluke 115 True-RMS Digital Multimeter",
        "115",
        "Compact True-RMS field-service digital multimeter.",
        _std("Standard", {"true_rms": "true"}),
    ),
    (
        "test-measurement",
        "Fluke",
        "Fluke 117 Electricians Multimeter",
        "117",
        "True-RMS multimeter with non-contact voltage detection.",
        _std("Standard", {"true_rms": "true"}),
    ),
    (
        "test-measurement",
        "UNI-T",
        "UNI-T UT33A+ Digital Multimeter",
        "UT33A+",
        "Entry-level auto-ranging multimeter for electronics students.",
        _std("Standard"),
    ),
    (
        "test-measurement",
        "UNI-T",
        "UNI-T UT61E+ True-RMS Digital Multimeter",
        "UT61E+",
        "High-count True-RMS bench/portable multimeter with USB.",
        _std("Standard", {"true_rms": "true"}),
    ),
    (
        "test-measurement",
        "UNI-T",
        "UNI-T UT210E Mini Clamp Meter",
        "UT210E",
        "True-RMS AC/DC mini clamp meter for current measurements.",
        _std("Standard", {"true_rms": "true"}),
    ),
    (
        "test-measurement",
        "UNI-T",
        "UNI-T UT123 Pocket Digital Multimeter",
        "UT123",
        "Compact student multimeter for quick continuity checks.",
        _std("Standard"),
    ),
    (
        "test-measurement",
        "Meco",
        "Meco 108B+TRMS Digital Multimeter",
        "108B+TRMS",
        "Indian engineering lab multimeter series.",
        _std("Standard", {"true_rms": "true"}),
    ),
    (
        "test-measurement",
        "Rigol",
        "Rigol DS1054Z Digital Storage Oscilloscope",
        "DS1054Z",
        "4-channel digital oscilloscope popular in university labs.",
        _std("Standard"),
    ),
    (
        "test-measurement",
        "Siglent",
        "Siglent SDS1104X-E Digital Oscilloscope",
        "SDS1104X-E",
        "4-channel super-phosphor digital oscilloscope.",
        _std("Standard"),
    ),
    (
        "test-measurement",
        "Hantek",
        "Hantek DSO2C10 Digital Storage Oscilloscope",
        "DSO2C10",
        "Entry-level dual-channel benchtop digital oscilloscope.",
        _std("Standard"),
    ),
    (
        "test-measurement",
        "Saleae",
        "Saleae Logic 8 USB Logic Analyzer",
        "LOGIC-8",
        "8-channel digital/analog USB protocol analyzer.",
        _std("Standard"),
    ),
    (
        "test-measurement",
        "Generic",
        "8-Channel 24MHz USB Logic Analyzer",
        None,
        "Compact student protocol analyzer for SPI/I2C/UART debugging.",
        _std("Standard"),
    ),
    (
        "test-measurement",
        "Generic",
        "30V 5A Adjustable DC Bench Power Supply",
        None,
        "Variable CV/CC benchtop power supply for circuit testing.",
        _std("Standard"),
    ),
    (
        "test-measurement",
        "Generic",
        "USB Type-C Voltage & Current Tester",
        None,
        "Inline USB power meter for embedded board diagnostics.",
        _std("Standard"),
    ),
    # --- 6. soldering-rework (12) ---
    (
        "soldering-rework",
        "Hakko",
        "Hakko FX-888D Digital Soldering Station",
        "FX-888D",
        "Temperature-controlled digital soldering station.",
        _std("IN 230V", {"region": "in"}, "IN"),
    ),
    (
        "soldering-rework",
        "Hakko",
        "Hakko FX-600 Adjustable Soldering Iron",
        "FX-600",
        "Portable temperature-adjustable ceramic-heater soldering iron.",
        _std("Standard"),
    ),
    (
        "soldering-rework",
        "Weller",
        "Weller WE1010 Digital Soldering Station",
        "WE1010",
        "70W digital soldering station for lab benches.",
        _std("IN 230V", {"region": "in"}, "IN"),
    ),
    (
        "soldering-rework",
        "Soldron",
        "Soldron 25W Micro Soldering Iron",
        "SI25A",
        "Classic Indian engineering student fixed-wattage soldering iron.",
        _std("25W", {"wattage_w": "25w"}),
    ),
    (
        "soldering-rework",
        "Soldron",
        "Soldron 60W Variable Temperature Soldering Station",
        None,
        "Budget benchtop soldering station for electronics labs.",
        _std("60W", {"wattage_w": "60w"}),
    ),
    (
        "soldering-rework",
        "Generic",
        "Aluminum Desoldering Pump (Solder Sucker)",
        None,
        "Spring-loaded manual vacuum desoldering tool.",
        _std("Standard"),
    ),
    (
        "soldering-rework",
        "Generic",
        "Desoldering Wick Braid (2.5mm)",
        None,
        "Flux-coated copper braid for clean pad rework.",
        _std("2.5mm"),
    ),
    (
        "soldering-rework",
        "Generic",
        "Rosin Core Solder Wire Reel",
        None,
        "Student electronics prototyping solder wire.",
        [("100g Spool", {"weight_kg": "0.1kg"}, "IN"), ("250g Spool", {"weight_kg": "0.25kg"}, "IN")],
    ),
    (
        "soldering-rework",
        "Generic",
        "No-Clean Rosin Soldering Flux Paste",
        None,
        "Flux paste for soldering and rework joints.",
        _std("Standard"),
    ),
    (
        "soldering-rework",
        "Generic",
        "Brass Tip Cleaner with Holder",
        None,
        "Dry soldering tip cleaning wire sponge in steel cup.",
        _std("Standard"),
    ),
    (
        "soldering-rework",
        "Generic",
        "Helping Hands PCB Holder with Magnifier",
        None,
        "Benchtop alligator-clip fixture for soldering PCBs.",
        _std("Standard"),
    ),
    (
        "soldering-rework",
        "Generic",
        "Silicone Heat-Resistant Soldering Mat",
        None,
        "ESD-friendly organized repair mat for soldering desks.",
        _std("Standard"),
    ),
    # --- 7. mechanical-drafting-tools (15) ---
    (
        "mechanical-drafting-tools",
        "Mitutoyo",
        "Mitutoyo Digital Vernier Caliper",
        "500-196-30",
        "Precision stainless-steel digital caliper for mechanical labs.",
        [("150mm", {"jaw_mm": "150mm"}, "IN"), ("200mm", {"jaw_mm": "200mm"}, "IN")],
    ),
    (
        "mechanical-drafting-tools",
        "Mitutoyo",
        "Mitutoyo Analog Vernier Caliper (150mm)",
        None,
        "Manual vernier caliper for metrology lab courses.",
        _std("150mm", {"jaw_mm": "150mm"}),
    ),
    (
        "mechanical-drafting-tools",
        "Mitutoyo",
        "Mitutoyo Outside Micrometer (0-25mm)",
        None,
        "Precision micrometer screw gauge for workshop measurements.",
        _std("0-25mm"),
    ),
    (
        "mechanical-drafting-tools",
        "Stanley",
        "Stanley Precision Screwdriver Set",
        None,
        "Multi-bit precision driver set for electronics and enclosures.",
        _std("Standard"),
    ),
    (
        "mechanical-drafting-tools",
        "Stanley",
        "Stanley Combination Pliers",
        None,
        "General-purpose steel pliers for mechanical/electrical labs.",
        _std("Standard"),
    ),
    (
        "mechanical-drafting-tools",
        "Stanley",
        "Stanley Adjustable Wrench",
        None,
        "Forged steel adjustable wrench for workshop assemblies.",
        _std("Standard"),
    ),
    (
        "mechanical-drafting-tools",
        "Taparia",
        "Taparia Wire Stripper & Cutter",
        None,
        "Insulated wire stripping tool for circuit wiring.",
        _std("Standard"),
    ),
    (
        "mechanical-drafting-tools",
        "Taparia",
        "Taparia Long Nose Pliers",
        None,
        "Needle-nose pliers for bending leads and holding fasteners.",
        _std("Standard"),
    ),
    (
        "mechanical-drafting-tools",
        "Taparia",
        "Taparia Allen Key (Hex Key) Set",
        None,
        "Metric hex key set for 3D printers and robotics frames.",
        _std("Metric Set"),
    ),
    (
        "mechanical-drafting-tools",
        "Taparia",
        "Taparia Line Tester / Voltage Screwdriver",
        None,
        "Neon phase indicator screwdriver for basic lab checks.",
        _std("Standard"),
    ),
    (
        "mechanical-drafting-tools",
        "Bosch",
        "Bosch Manual Measuring Tape (5m)",
        None,
        "Compact steel measuring tape for civil/mechanical labs.",
        _std("5m"),
    ),
    (
        "mechanical-drafting-tools",
        "Generic",
        "Mini Drafter for Engineering Drawing",
        None,
        "Adjustable parallel-rule mini drafter for A1/A2 boards.",
        _std("Standard"),
    ),
    (
        "mechanical-drafting-tools",
        "Generic",
        "Engineering Drawing Compass & Instrument Set",
        None,
        "Student geometric instrument box for engineering graphics.",
        _std("Standard"),
    ),
    (
        "mechanical-drafting-tools",
        "Generic",
        "Dupont Terminal Crimping Tool",
        None,
        "Ratcheting crimper for 2.54mm header and JST connectors.",
        _std("Standard"),
    ),
    (
        "mechanical-drafting-tools",
        "Generic",
        "ESD-Safe Stainless Precision Tweezer Set",
        None,
        "Anti-static tweezers for SMD components and wiring.",
        _std("Set"),
    ),
    # --- 8. lab-safety-ppe (10) ---
    (
        "lab-safety-ppe",
        "3M",
        "3M Clear Safety Goggles",
        None,
        "Impact-resistant protective eyewear for workshop and chem labs.",
        _std("Clear Lens"),
    ),
    (
        "lab-safety-ppe",
        "3M",
        "3M Disposable Particulate Respirator",
        None,
        "Dust/particulate respirator mask for sanding and workshop tasks.",
        _std("Standard"),
    ),
    (
        "lab-safety-ppe",
        "3M",
        "3M Foam Earplugs",
        None,
        "Hearing protection for loud machining laboratories.",
        _std("Standard"),
    ),
    (
        "lab-safety-ppe",
        "Generic",
        "Cotton Engineering Lab Coat (White)",
        None,
        "Full-sleeve cotton apron/coat for chemistry and electronics labs.",
        [("Medium", {"size": "m"}, "IN"), ("Large", {"size": "l"}, "IN")],
    ),
    (
        "lab-safety-ppe",
        "Generic",
        "Mechanical Workshop Apron (Cotton/Canvas)",
        None,
        "Heavy-duty workshop coat for fitting, carpentry, and foundry labs.",
        _std("Standard"),
    ),
    (
        "lab-safety-ppe",
        "Generic",
        "Nitrile Laboratory Gloves (Box)",
        None,
        "Powder-free disposable gloves for chemical/soldering labs.",
        _std("Box"),
    ),
    (
        "lab-safety-ppe",
        "Generic",
        "Heat-Resistant Workshop Gloves",
        None,
        "Protective gloves for foundry and mechanical fabrication labs.",
        _std("Pair"),
    ),
    (
        "lab-safety-ppe",
        "Generic",
        "Anti-Static ESD Wrist Strap",
        None,
        "Grounding strap to protect CMOS ICs and dev boards.",
        _std("Standard"),
    ),
    (
        "lab-safety-ppe",
        "Generic",
        "Steel-Toe Safety Shoes (Workshop)",
        None,
        "Protective footwear for mechanical and civil workshops.",
        _std("Standard"),
    ),
    (
        "lab-safety-ppe",
        "Generic",
        "Safety Helmet / Hard Hat (Civil Site Lab)",
        None,
        "Protective hard hat for civil surveying and site visits.",
        _std("Standard"),
    ),
    # --- 9. scientific-calculators (10) ---
    (
        "scientific-calculators",
        "Casio",
        "Casio fx-991CW ClassWiz Scientific Calculator",
        "FX-991CW",
        "Non-programmable scientific calculator with high-res natural display.",
        _std("ClassWiz CW", {"model_suffix": "cw", "programmable": "false"}),
    ),
    (
        "scientific-calculators",
        "Casio",
        "Casio fx-991EX ClassWiz Scientific Calculator",
        "FX-991EX",
        "Non-programmable scientific calculator (previous-gen EX suffix).",
        _std("ClassWiz EX", {"model_suffix": "ex", "programmable": "false"}),
    ),
    (
        "scientific-calculators",
        "Casio",
        "Casio fx-991ES Plus 2nd Edition",
        "FX-991ES-PLUS-2",
        "Non-programmable scientific calculator for engineering exams.",
        _std("2nd Edition", {"edition": "2", "programmable": "false"}),
    ),
    (
        "scientific-calculators",
        "Casio",
        "Casio fx-82MS 2nd Edition",
        "FX-82MS-2",
        "Basic non-programmable scientific calculator.",
        _std("2nd Edition", {"edition": "2", "programmable": "false"}),
    ),
    (
        "scientific-calculators",
        "Casio",
        "Casio fx-82ES Plus 2nd Edition",
        "FX-82ES-PLUS-2",
        "Natural-textbook-display non-programmable calculator.",
        _std("2nd Edition", {"edition": "2", "programmable": "false"}),
    ),
    (
        "scientific-calculators",
        "Casio",
        "Casio fx-100MS 2nd Edition",
        "FX-100MS-2",
        "2-line display non-programmable scientific calculator.",
        _std("2nd Edition", {"edition": "2", "programmable": "false"}),
    ),
    (
        "scientific-calculators",
        "Texas Instruments",
        "TI-36X Pro Scientific Calculator",
        "TI-36X-PRO",
        "MultiView non-programmable scientific calculator.",
        _std("Standard", {"programmable": "false"}),
    ),
    (
        "scientific-calculators",
        "Texas Instruments",
        "TI-30XIIS Scientific Calculator",
        "TI-30XIIS",
        "Two-line solar/battery scientific calculator.",
        _std("Standard", {"programmable": "false"}),
    ),
    (
        "scientific-calculators",
        "HP",
        "HP 300s+ Scientific Calculator",
        "HP-300S+",
        "Textbook-display non-programmable scientific calculator.",
        _std("Standard", {"programmable": "false"}),
    ),
    (
        "scientific-calculators",
        "Casio",
        "Casio fx-9750GIII Graphing Calculator",
        "FX-9750GIII",
        "Programmable graphing calculator (check college exam rules).",
        _std("Graphing", {"programmable": "true"}),
    ),
    # --- 10. engineering-textbooks (20) ---
    (
        "engineering-textbooks",
        "Pearson",
        "Introduction to Algorithms (CLRS)",
        None,
        "Core textbook for Data Structures and Algorithms courses.",
        [
            ("Indian Paperback", {"binding": "paperback", "print_region": "in"}, "IN"),
            ("International Hardcover", {"binding": "hardcover", "print_region": "intl"}, "US"),
        ],
    ),
    (
        "engineering-textbooks",
        "Wiley",
        "Operating System Concepts (Silberschatz)",
        None,
        "Standard undergraduate Operating Systems reference textbook.",
        _std("Indian Edition", {"binding": "paperback", "print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "Pearson",
        "Computer Networking: A Top-Down Approach (Kurose & Ross)",
        None,
        "Core Computer Networks textbook.",
        _std("Indian Edition", {"binding": "paperback", "print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "McGraw Hill",
        "Database System Concepts (Silberschatz, Korth & Sudarshan)",
        None,
        "Standard DBMS course textbook.",
        _std("Indian Edition", {"binding": "paperback", "print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "McGraw Hill",
        "Computer Organization and Design (Patterson & Hennessy)",
        None,
        "Computer Architecture core textbook.",
        _std("Standard Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "Pearson",
        "Compilers: Principles, Techniques, and Tools (Dragon Book)",
        None,
        "Standard Compiler Design reference textbook.",
        _std("Indian Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "Pearson",
        "Artificial Intelligence: A Modern Approach (Russell & Norvig)",
        None,
        "Core AI textbook for CSE/AI-ML branches.",
        _std("Indian Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "Springer",
        "Pattern Recognition and Machine Learning (Bishop)",
        None,
        "Statistical machine learning reference textbook.",
        _std("Standard Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "O'Reilly",
        "Designing Data-Intensive Applications (Kleppmann)",
        None,
        "Distributed systems and backend architecture reference.",
        _std("Paperback", {"binding": "paperback"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "Oxford University Press",
        "Microelectronic Circuits (Sedra & Smith)",
        None,
        "Core Analog Electronics textbook for ECE/EEE.",
        _std("Indian Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "Pearson",
        "Signals and Systems (Oppenheim & Willsky)",
        None,
        "Standard Signals & Systems textbook for ECE/EEE.",
        _std("Indian Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "Pearson",
        "Electronic Devices and Circuit Theory (Boylestad)",
        None,
        "Foundational semiconductor devices textbook.",
        _std("Indian Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "Pearson",
        "Digital Design (M. Morris Mano)",
        None,
        "Digital logic design textbook for CS/ECE/EEE.",
        _std("Indian Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "McGraw Hill",
        "Modern Control Engineering (Ogata)",
        None,
        "Control Systems Engineering textbook.",
        _std("Indian Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "McGraw Hill",
        "Fundamentals of Electric Circuits (Alexander & Sadiku)",
        None,
        "Circuit theory textbook for EEE/ECE.",
        _std("Indian Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "Wiley",
        "Engineering Electromagnetics (Hayt & Buck)",
        None,
        "Electromagnetics textbook for ECE/EEE.",
        _std("Indian Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "McGraw Hill",
        "Shigley's Mechanical Engineering Design",
        None,
        "Mechanical machine design reference textbook.",
        _std("Indian Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "McGraw Hill",
        "Thermodynamics: An Engineering Approach (Cengel & Boles)",
        None,
        "Core Thermodynamics textbook for Mechanical/Chemical.",
        _std("Indian Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "Wiley",
        "Higher Engineering Mathematics (B.S. Grewal)",
        None,
        "Widely prescribed Indian engineering mathematics textbook.",
        _std("Indian Edition", {"print_region": "in"}, "IN"),
    ),
    (
        "engineering-textbooks",
        "Pearson",
        "Engineering Mechanics (Hibbeler)",
        None,
        "Statics and Dynamics textbook for first-year/Civil/Mechanical.",
        _std("Indian Edition", {"print_region": "in"}, "IN"),
    ),
    # --- 11. laptops-workstations (14) ---
    (
        "laptops-workstations",
        "Lenovo",
        "Lenovo ThinkPad E14",
        "THINKPAD-E14",
        "Business-class engineering laptop line (variant specs illustrative only).",
        [
            ("8GB RAM / 512GB SSD", {"ram_gb": "8GB", "storage_gb": "512GB"}, "IN"),
            ("16GB RAM / 512GB SSD", {"ram_gb": "16GB", "storage_gb": "512GB"}, "IN"),
        ],
    ),
    (
        "laptops-workstations",
        "Lenovo",
        "Lenovo IdeaPad Slim 5",
        "IDEAPAD-SLIM-5",
        "Lightweight student coding laptop series.",
        [("16GB RAM / 512GB SSD", {"ram_gb": "16GB", "storage_gb": "512GB"}, "IN")],
    ),
    (
        "laptops-workstations",
        "Lenovo",
        "Lenovo LOQ Gaming & CAD Laptop",
        "LOQ-15",
        "Discrete-GPU student laptop line for CAD and ML workloads.",
        [("16GB RAM / 512GB SSD", {"ram_gb": "16GB", "storage_gb": "512GB"}, "IN")],
    ),
    (
        "laptops-workstations",
        "Lenovo",
        "Lenovo ThinkPad P14s Mobile Workstation",
        "THINKPAD-P14S",
        "Workstation-grade portable engineering laptop line.",
        _std("Standard Config"),
    ),
    (
        "laptops-workstations",
        "Dell",
        "Dell Inspiron 14",
        "INSPIRON-14",
        "Mainstream student productivity and coding laptop line.",
        _std("Standard Config"),
    ),
    (
        "laptops-workstations",
        "Dell",
        "Dell Latitude 5440",
        "LATITUDE-5440",
        "Durable enterprise laptop line suitable for CS labs.",
        _std("Standard Config"),
    ),
    (
        "laptops-workstations",
        "Dell",
        "Dell G15 Performance Laptop",
        "G15",
        "Discrete-GPU laptop line for simulations and CAD.",
        _std("Standard Config"),
    ),
    (
        "laptops-workstations",
        "HP",
        "HP Pavilion 15",
        "PAVILION-15",
        "General-purpose student laptop line.",
        _std("Standard Config"),
    ),
    (
        "laptops-workstations",
        "HP",
        "HP Victus 15",
        "VICTUS-15",
        "Entry discrete-GPU laptop line for 3D CAD and ML.",
        _std("Standard Config"),
    ),
    (
        "laptops-workstations",
        "HP",
        "HP ProBook 440",
        "PROBOOK-440",
        "Business-grade student coding laptop line.",
        _std("Standard Config"),
    ),
    (
        "laptops-workstations",
        "Asus",
        "ASUS Vivobook 15",
        "VIVOBOOK-15",
        "Budget-friendly mainstream student laptop series.",
        _std("Standard Config"),
    ),
    (
        "laptops-workstations",
        "Asus",
        "ASUS ROG Zephyrus G14",
        "ZEPHYRUS-G14",
        "Compact high-performance laptop line for ML and rendering.",
        _std("Standard Config"),
    ),
    (
        "laptops-workstations",
        "Apple",
        "Apple MacBook Air 13-inch (M2)",
        "MBA-13-M2",
        "ARM-based ultrabook popular for software engineering.",
        [
            ("8GB RAM / 256GB SSD", {"ram_gb": "8GB", "storage_gb": "256GB"}, "IN"),
            ("16GB RAM / 512GB SSD", {"ram_gb": "16GB", "storage_gb": "512GB"}, "IN"),
        ],
    ),
    (
        "laptops-workstations",
        "Apple",
        "Apple MacBook Pro 14-inch",
        "MBP-14",
        "Pro-tier ARM laptop for heavy compilation and dev workloads.",
        _std("Standard Config"),
    ),
    # --- 12. 3d-printing-materials (12) ---
    (
        "3d-printing-materials",
        "eSUN",
        "eSUN PLA+ Filament (1.75mm, 1kg)",
        "ESUN-PLA-PLUS",
        "Enhanced PLA filament spool for student prototyping prints.",
        _std("1.75mm 1kg", {"diameter_mm": "1.75mm", "weight_kg": "1kg"}),
    ),
    (
        "3d-printing-materials",
        "eSUN",
        "eSUN PETG Filament (1.75mm, 1kg)",
        "ESUN-PETG",
        "Tough chemical-resistant filament for functional brackets.",
        _std("1.75mm 1kg", {"diameter_mm": "1.75mm", "weight_kg": "1kg"}),
    ),
    (
        "3d-printing-materials",
        "eSUN",
        "eSUN ABS+ Filament (1.75mm, 1kg)",
        "ESUN-ABS-PLUS",
        "Higher-temp engineering filament (enclosure recommended).",
        _std("1.75mm 1kg", {"diameter_mm": "1.75mm", "weight_kg": "1kg"}),
    ),
    (
        "3d-printing-materials",
        "eSUN",
        "eSUN eTPU-95A Flexible Filament (1.75mm, 1kg)",
        "ESUN-TPU-95A",
        "Flexible filament for bumpers, gaskets, and robotics wheels.",
        _std("1.75mm 1kg", {"diameter_mm": "1.75mm", "weight_kg": "1kg"}),
    ),
    (
        "3d-printing-materials",
        "Bambu Lab",
        "Bambu Lab PLA Basic Filament (1.75mm, 1kg)",
        "BAMBU-PLA-BASIC",
        "General-purpose rapid prototyping PLA filament.",
        _std("1.75mm 1kg", {"diameter_mm": "1.75mm", "weight_kg": "1kg"}),
    ),
    (
        "3d-printing-materials",
        "Bambu Lab",
        "Bambu Lab PETG Translucent Filament (1.75mm, 1kg)",
        "BAMBU-PETG",
        "Durable PETG filament spool for enclosures.",
        _std("1.75mm 1kg", {"diameter_mm": "1.75mm", "weight_kg": "1kg"}),
    ),
    (
        "3d-printing-materials",
        "Creality",
        "Creality Ender-PLA Filament (1.75mm, 1kg)",
        "ENDER-PLA",
        "Entry-level student PLA filament spool.",
        _std("1.75mm 1kg", {"diameter_mm": "1.75mm", "weight_kg": "1kg"}),
    ),
    (
        "3d-printing-materials",
        "Creality",
        "Creality Ender-3 V3 SE 3D Printer",
        "ENDER-3-V3-SE",
        "Student-grade FDM 3D printer with auto-bed leveling.",
        _std("Standard"),
    ),
    (
        "3d-printing-materials",
        "Bambu Lab",
        "Bambu Lab A1 Mini 3D Printer",
        "BAMBU-A1-MINI",
        "Compact high-speed desktop FDM 3D printer.",
        _std("Standard"),
    ),
    (
        "3d-printing-materials",
        "Generic",
        "MK8 Brass 3D Printer Nozzle Assortment (0.4mm)",
        None,
        "Replacement brass extruder nozzles for FDM printers.",
        _std("0.4mm"),
    ),
    (
        "3d-printing-materials",
        "Generic",
        "PEI Textured Magnetic Build Plate",
        None,
        "Flexible removable build surface for FDM printers.",
        _std("Standard"),
    ),
    (
        "3d-printing-materials",
        "Generic",
        "M3 Brass Threaded Heat-Set Inserts Pack",
        None,
        "Knurled heat-set inserts for robust 3D-printed assemblies.",
        _std("M3 Pack"),
    ),
]

# Checkpoint 4A F-04 Remediation: strict per-(title, variant_label) allowlist of
# manufacturer-supported model/part numbers. Unverified shorthand, generic module names,
# laptop marketing lines, and mismatched caliper MPNs (e.g., 500-196-30 on 200mm) are
# explicitly stored as NULL rather than inventing or reusing unverified codes.
VERIFIED_VARIANT_MODEL_NUMBERS: dict[tuple[str, str], str] = {
    ("BME280 Environmental Sensor Module", "Standard"): "BME280",
    ("BMP280 Barometric Pressure Sensor", "Standard"): "BMP280",
    ("Casio fx-9750GIII Graphing Calculator", "Graphing"): "FX-9750GIII",
    ("Casio fx-991CW ClassWiz Scientific Calculator", "ClassWiz CW"): "FX-991CW",
    ("Casio fx-991EX ClassWiz Scientific Calculator", "ClassWiz EX"): "FX-991EX",
    ("DRV8825 Stepper Motor Driver Carrier", "Standard"): "DRV8825",
    ("ESP32-C3-DevKitM-1", "Standard"): "ESP32-C3-DEVKITM-1",
    ("ESP32-S3-DevKitC-1", "Standard"): "ESP32-S3-DEVKITC-1",
    ("Fluke 101 Digital Multimeter", "Standard"): "101",
    ("Fluke 115 True-RMS Digital Multimeter", "Standard"): "115",
    ("Fluke 117 Electricians Multimeter", "Standard"): "117",
    ("HP 300s+ Scientific Calculator", "Standard"): "HP-300S+",
    ("Hakko FX-600 Adjustable Soldering Iron", "Standard"): "FX-600",
    ("Hakko FX-888D Digital Soldering Station", "IN 230V"): "FX-888D",
    ("Hantek DSO2C10 Digital Storage Oscilloscope", "Standard"): "DSO2C10",
    ("L293D Motor Driver IC", "DIP-16"): "L293D",
    ("L298N Dual H-Bridge Motor Driver Module", "Standard"): "L298N",
    ("LM35 Analog Temperature Sensor", "TO-92"): "LM35",
    ("LM358 Dual Operational Amplifier IC", "DIP-8"): "LM358",
    ("LM7805 Linear Voltage Regulator IC", "TO-220"): "LM7805",
    ("MG996R Metal Gear Servo Motor", "Standard"): "MG996R",
    ("MPU-6050 6-Axis Accelerometer & Gyroscope", "Standard"): "MPU-6050",
    ("Meco 108B+TRMS Digital Multimeter", "Standard"): "108B+TRMS",
    ("Mitutoyo Digital Vernier Caliper", "150mm"): "500-196-30",
    ("NE555 Precision Timer IC", "DIP-8"): "NE555",
    ("Rigol DS1054Z Digital Storage Oscilloscope", "Standard"): "DS1054Z",
    ("SG90 Micro Servo Motor", "Standard"): "SG90",
    ("Siglent SDS1104X-E Digital Oscilloscope", "Standard"): "SDS1104X-E",
    ("Soldron 25W Micro Soldering Iron", "25W"): "SI25A",
    ("TI-30XIIS Scientific Calculator", "Standard"): "TI-30XIIS",
    ("TI-36X Pro Scientific Calculator", "Standard"): "TI-36X-PRO",
    ("UNI-T UT123 Pocket Digital Multimeter", "Standard"): "UT123",
    ("UNI-T UT210E Mini Clamp Meter", "Standard"): "UT210E",
    ("UNI-T UT33A+ Digital Multimeter", "Standard"): "UT33A+",
    ("UNI-T UT61E+ True-RMS Digital Multimeter", "Standard"): "UT61E+",
    ("Weller WE1010 Digital Soldering Station", "IN 230V"): "WE1010",
}


async def seed_phase4a_catalogue(db: AsyncSession) -> dict[str, int]:
    """Idempotently seed baseline provider_configs + 168 real demo products (zero prices/offers)."""
    providers_added = 0
    for pdata in DEFAULT_PROVIDER_CONFIGS:
        existing_p = (
            await db.execute(select(ProviderConfig).where(ProviderConfig.provider_key == pdata["provider_key"]))
        ).scalar_one_or_none()
        if existing_p is None:
            db.add(ProviderConfig(**pdata))
            providers_added += 1

    categories_by_slug: dict[str, ProductCategory] = {}
    categories_added = 0
    for cdata in DEMO_CATEGORIES:
        existing_c = (
            await db.execute(select(ProductCategory).where(ProductCategory.slug == cdata["slug"]))
        ).scalar_one_or_none()
        if existing_c is None:
            existing_c = ProductCategory(**cdata)
            db.add(existing_c)
            await db.flush()
            categories_added += 1
        categories_by_slug[cdata["slug"]] = existing_c

    brands_by_name: dict[str, Brand] = {}
    brands_added = 0
    unique_brand_names = sorted({p[1] for p in DEMO_PRODUCTS})
    for bname in unique_brand_names:
        existing_b = (
            await db.execute(select(Brand).where(func.lower(Brand.name) == bname.lower()))
        ).scalar_one_or_none()
        if existing_b is None:
            existing_b = Brand(name=bname, slug=slugify(bname, max_len=160))
            db.add(existing_b)
            await db.flush()
            brands_added += 1
        elif existing_b.slug is None:
            existing_b.slug = slugify(bname, max_len=160)
        brands_by_name[bname] = existing_b

    products_added = 0
    variants_added = 0
    variants_updated = 0
    for cat_slug, brand_name, title, _legacy_model_num, description, variants in DEMO_PRODUCTS:
        cat = categories_by_slug[cat_slug]
        brand = brands_by_name[brand_name]
        prod_slug = slugify(
            f"{brand_name}-{title}" if not title.lower().startswith(brand_name.lower()) else title,
            max_len=200,
        )
        existing_prod = (await db.execute(select(Product).where(Product.slug == prod_slug))).scalar_one_or_none()
        if existing_prod is None:
            existing_prod = Product(
                category_id=cat.id,
                brand_id=brand.id,
                slug=prod_slug,
                title=title,
                description=description,
                is_active=True,
                is_demo_seed=True,
            )
            db.add(existing_prod)
            await db.flush()
            products_added += 1

        for var_label, raw_diffs, region in variants:
            # Strict F-04 provenance: only retain verified per-(title, variant_label) model numbers.
            verified_model_num = VERIFIED_VARIANT_MODEL_NUMBERS.get((title, var_label))
            norm_diffs = normalize_differentiators(raw_diffs)
            primary_id = verified_model_num or prod_slug
            fp = compute_sku_fingerprint(
                category_family=cat_slug,
                brand_name=brand_name,
                primary_id=primary_id,
                differentiators=norm_diffs,
                region_code=region,
            )
            existing_var = (
                await db.execute(
                    select(ProductVariant).where(
                        ProductVariant.product_id == existing_prod.id,
                        ProductVariant.variant_label == var_label,
                        ProductVariant.is_demo_seed.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if existing_var is None:
                existing_by_fp = (
                    await db.execute(select(ProductVariant).where(ProductVariant.sku_fingerprint == fp))
                ).scalar_one_or_none()
                if existing_by_fp is None:
                    db.add(
                        ProductVariant(
                            product_id=existing_prod.id,
                            sku_fingerprint=fp,
                            variant_label=var_label,
                            differentiators=norm_diffs,
                            mpn_or_isbn=None,
                            gtin=None,
                            model_number=verified_model_num,
                            region_code=region,
                            is_demo_seed=True,
                        )
                    )
                    variants_added += 1
            else:
                changed = False
                if existing_var.model_number != verified_model_num:
                    existing_var.model_number = verified_model_num
                    changed = True
                if dict(existing_var.differentiators or {}) != norm_diffs:
                    existing_var.differentiators = norm_diffs
                    changed = True
                if existing_var.sku_fingerprint != fp:
                    existing_var.sku_fingerprint = fp
                    changed = True
                if changed:
                    variants_updated += 1

    await db.commit()
    return {
        "providers_added": providers_added,
        "categories_added": categories_added,
        "brands_added": brands_added,
        "products_added": products_added,
        "variants_added": variants_added,
        "variants_updated": variants_updated,
        "total_demo_products_defined": len(DEMO_PRODUCTS),
        "verified_model_numbers_retained": len(VERIFIED_VARIANT_MODEL_NUMBERS),
    }


async def _main() -> None:
    async with async_session_factory() as session:
        summary = await seed_phase4a_catalogue(session)
    await engine.dispose()
    print(f"Phase 4A demo catalogue seed completed: {summary}")


if __name__ == "__main__":
    asyncio.run(_main())
