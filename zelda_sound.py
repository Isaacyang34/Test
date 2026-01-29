import math
import wave
import struct

def generate_tone(frequency, duration_ms, sample_rate=44100, volume=0.5):
    n_samples = int(sample_rate * (duration_ms / 1000.0))
    audio = []
    for x in range(n_samples):
        # 生成正弦波
        value = math.sin(2 * math.pi * frequency * (x / sample_rate))
        # 轉換為 16-bit 整數
        packed_value = struct.pack('h', int(value * 32767.0 * volume))
        audio.append(packed_value)
    return audio

def create_zelda_fanfare(filename='zelda_sound.wav'):
    sample_rate = 44100
    # 經典的 "Item Get" 音符頻率 (大約值)
    # G5, F#5, D#5, A4, G#4, E5, G#5, C6
    notes = [
        (783.99, 120), # G5
        (739.99, 120), # F#5
        (622.25, 120), # D#5
        (440.00, 120), # A4
        (415.30, 120), # G#4
        (659.25, 120), # E5
        (830.61, 120), # G#5
        (1046.50, 600) # C6 (長音)
    ]
    
    with wave.open(filename, 'w') as wav_file:
        # 設定參數: 1聲道, 2bytes(16bit), 取樣率
        wav_file.setparams((1, 2, sample_rate, 0, 'NONE', 'not compressed'))
        
        for freq, duration in notes:
            tone_data = generate_tone(freq, duration, sample_rate)
            for frame in tone_data:
                wav_file.writeframes(frame)
                
    print(f"成功生成: {filename}")

if __name__ == "__main__":
    create_zelda_fanfare()