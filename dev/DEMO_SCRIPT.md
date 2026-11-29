# CampusPulse — 5-Minute Live Presentation Script

Use this exact click sequence and accompanying explanation to present CampusPulse to evaluators and stakeholders.

---

### Step 1: Login & Guest Access (0:00 - 0:45)
- **Action**: Open `/login`. Click **👤 Continue as guest (demo)**.
- **Say**: *"CampusPulse is an autonomous, software-only campus energy management system. It eliminates vacant classroom power waste without needing expensive IoT hardware. Notice we can sign in instantly with a guest demo role or via verified administrator credentials."*

---

### Step 2: Dashboard & Live Operations (0:45 - 1:30)
- **Action**: On Dashboard `/`, click **▶ Start simulation**.
- **Say**: *"The central dashboard displays real-time energy telemetry across 11 campus rooms. The liquid gauge animates today's overall efficiency, while the real-world equivalents card converts saved kWh into tangible metrics: trees saved, phone charges, and monetary rupees avoided based on our configured tariff."*

---

### Step 3: Hardware Demonstration & OpenCV Preview (1:30 - 2:30)
- **Action**: Point out Room R11 or show the local OpenCV preview window if running locally.
- **Say**: *"Demonstration Room R11 interfaces with live webcam occupancy tracking using YOLO edge detection. Video frames are analyzed purely in ephemeral RAM and discarded immediately—zero images or video files are ever saved to disk. When occupants leave, the vacancy timer counts down and cleanly switches off virtual devices."*

---

### Step 4: 3D Digital Twin & What-If Simulator (2:30 - 3:30)
- **Action**: Open `/rooms-3d`. Select a room and toggle **Low effects**. Then navigate to `/whatif`.
- **Say**: *"Our Three.js 3D digital twin features smooth fly-in camera transitions, power-off flash animations, and active wiring particle streams. On the What-If Simulator page, facility managers can drag the vacancy delay slider from 1 to 30 minutes to replay the past 30 days and discover the optimal trade-off between energy saved and preventing accidental occupant cut-offs."*

---

### Step 5: Pilot Mode & Relay Gateway (3:30 - 4:30)
- **Action**: Open `/pilot` and then `/relay-gateway`. Click **⚡ Simulate Relay Fault**.
- **Say**: *"In Pilot Mode, attendants can input real device wattages and log ground-truth spot-checks. In the Relay Gateway, commands are dispatched to drivers. Watch what happens when I simulate a hardware timeout: the gateway retries 3 times, locks into FAIL-SAFE mode, raises a critical alert, and records an immutable audit log entry."*

---

### Step 6: Printable ESG Report & Privacy Proof (4:30 - 5:00)
- **Action**: Open `/privacy` and `/esg/print`.
- **Say**: *"Finally, our Privacy page confirms 0 camera images exist on disk, and the printable ESG report auto-generates Environmental, Social, and Governance pillars with an executive summary ready for campus leadership."*
