window.RoomEffects = {
  updateFans(fans, isOn, lowEffects) {
    const target = isOn ? (lowEffects ? 0.05 : 0.14) : 0;
    fans.forEach(f => {
      f.userData.speed = (f.userData.speed || 0) + (target - (f.userData.speed || 0)) * 0.06;
      f.rotation.y += f.userData.speed;
    });
  },
  updateLights(lights, isOn) {
    lights.forEach(l => {
      if (l.material && l.material.emissiveIntensity !== undefined) {
        l.material.emissiveIntensity += ((isOn ? 0.8 : 0.0) - l.material.emissiveIntensity) * 0.1;
      }
    });
  },
  updateProjector(beam, isOn) {
    if (beam) beam.visible = !!isOn;
  },
  updateAcLed(led, isOn) {
    if (led && led.material) {
      led.material.color.setHex(isOn ? 0x10b981 : 0x475569);
      led.material.emissive.setHex(isOn ? 0x10b981 : 0x000000);
    }
  }
};
