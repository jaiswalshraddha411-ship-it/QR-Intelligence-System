# QR Intelligence System — Moderate Upgrade

A Flask-based QR analysis project with URL, UPI payment, and text classification.

## Features
- Upload QR images and decode one or multiple QR payloads.
- Decode using `pyzbar`, with OpenCV QR detection as a fallback.
- Analyze pasted URL / UPI / text payloads.
- Explainable heuristic risk scoring with LOW, MEDIUM, HIGH, and CRITICAL levels.
- URL checks for HTTP, raw IP hosts, embedded credentials, punycode, known shorteners, and suspicious keywords.
- UPI checks for missing payee address, invalid amounts, unusually high amounts, and suspicious payee keywords.
- Upload validation, 5 MB limit, safe unique temporary filenames, and automatic cleanup.
- Responsive interface and safer DOM rendering for decoded content.
- Health endpoint: `GET /api/health`.

## Setup (Windows PowerShell)

```powershell
cd qr_intelligence_moderate
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000` in your browser.

## Important note about QR decoding on Windows
`pyzbar` may require the native ZBar library on some Windows installations. The application attempts to use OpenCV QR decoding if `pyzbar` cannot load or decode the image. If decoding still fails, use a clear image and ensure OpenCV is installed correctly.

## API examples

### Analyze text
```powershell
Invoke-RestMethod -Uri http://127.0.0.1:5000/api/analyze-qr -Method Post -ContentType "application/json" -Body '{"raw_text":"https://example.com"}'
```

### Health check
```powershell
Invoke-RestMethod http://127.0.0.1:5000/api/health
```

## Risk scoring limitations
This is a local, rule-based educational prototype. It does not contact websites, check domain reputation, verify a UPI account, or guarantee that a QR code is safe. A LOW score does not prove safety. Users should independently verify the recipient and destination before paying or opening links.


## Broader QR image detection
The image decoder now tries multiple image-processing variants (grayscale,
contrast enhancement, adaptive thresholding, Otsu thresholding, sharpening,
and rotated views) and uses pyzbar/ZBar with OpenCV as a fallback. This improves
detection of small, low-contrast, rotated, or unevenly lit QR codes.

The decoder can read QR payloads such as website links, UPI payment strings,
plain text, Wi-Fi setup strings, contact cards, email/SMS links, and other
content encoded as text. The current report classifies payloads into URL,
payment, or text; it does not yet provide a specialized parser for every QR
standard or guarantee decoding of every damaged/obscured image.
