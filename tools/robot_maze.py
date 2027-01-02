from tools.base import Tool


class RobotMazeTool(Tool):
    def __init__(self):
        super().__init__(
            id="robot_maze",
            name="روبوت المتاهة",
            description="الطالب يحرك روبوت في متاهة بأوامر بايثون حقيقية، ويشوف الكود يشتغل سطر سطر. مراحل لأول وثاني "
                        "وثالث متوسط على دروس المهارات الرقمية، برابط يفتحه الطالب بدون حساب.",
            icon="🤖",
            accept=[],
            template="tools/robot_maze.html",
            max_files=0,
        )

    def process(self, files, options):
        raise ValueError("هذه الأداة لا تحتاج إلى رفع ملفات")
