"""Exercise the real VoxCPM2 adapter without using any personal audio or a board."""
import tempfile
from host_app.story import StoryManager
from pineacam_app.monitor.speaker import parse_wav


def main():
    with tempfile.TemporaryDirectory() as d:
        manager = StoryManager(directory=d)
        for mode, line in [('design', '月亮从窗边探出头，轻轻说，今天的故事，就从一只小熊开始。'),
                           ('clone', '星星眨了眨眼睛，小熊抱着枕头，慢慢睡着了。')]:
            manager.synthesize(line, mode=mode, voice_desc='温和自然的成年女声')
            wav, meta = manager.last_wav()
            pcm, seconds = parse_wav(wav)
            if meta['mode'] != mode or seconds < 1 or not any(pcm):
                raise RuntimeError('Invalid output for '+mode)
            print(mode, round(seconds, 2), 's, 16 kHz mono PCM, accepted by CAM parser')
            if mode == 'design':
                manager.save_voice(wav)
        manager.delete_voice()
        if manager.ref_path.exists() or manager.last_wav()[0] is not None:
            raise RuntimeError('Temporary reference or clone was not cleared')


if __name__ == '__main__':
    main()
