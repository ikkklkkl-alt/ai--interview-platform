"""Mock LLM 客户端：无 API Key 时提供确定性模拟输出，保证完整链路可体验。

模拟输出会从输入中提取技术关键词（如 Python / Vue / Redis），让演示效果更贴近真实简历。
"""
from __future__ import annotations
import hashlib
import re
from typing import Any

from pydantic import BaseModel

from app.ai import prompts

from app.ai.schemas import (
    AnswerEvaluation,
    JobMatchOutput,
    ParsedResume,
    QuestionSet,
    ReportNarrative,
)

KNOWN_KEYWORDS = [
    "Python", "Java", "Go", "C++", "C#", "Rust", "TypeScript", "JavaScript",
    "Node.js", "Vue", "React", "Angular", "Spring", "SpringBoot", "MyBatis",
    "MySQL", "PostgreSQL", "Redis", "MongoDB", "Kafka", "RabbitMQ",
    "Docker", "Kubernetes", "Nginx", "Linux", "Git", "微服务", "分布式",
    "高并发", "机器学习", "深度学习", "PyTorch", "TensorFlow", "NLP",
    "推荐系统", "SQL", "pandas", "Spark", "Flink", "Hadoop", "Hive",
    "数据结构", "算法", "计算机网络", "操作系统", "HTTP", "TCP",
    "数据分析", "测试", "自动化测试", "产品", "用户研究",
]


def extract_keywords(text: str, limit: int = 8) -> list[str]:
    """从任意文本中提取已知技术关键词。"""
    lowered = text.lower()
    found: list[str] = []
    for kw in KNOWN_KEYWORDS:
        if kw.lower() in lowered:
            found.append(kw)
            if len(found) >= limit:
                break
    return found or ["Python", "MySQL", "Redis"]


def _seed(text: str) -> int:
    return int(hashlib.md5(text.encode("utf-8")).hexdigest()[:8], 16)


def _pick(seed: int, options: list[str]) -> str:
    return options[seed % len(options)]


class MockLLMClient:
    """与 LLMClient 接口一致的模拟实现。"""

    def chat(self, system: str, user: str, *, json_mode: bool = False) -> str:
        raise NotImplementedError("Mock 模式仅支持结构化调用 chat_json")

    def chat_json(self, task: str, system: str, user: str, schema: type[BaseModel]) -> BaseModel:
        handlers: dict[str, Any] = {
            "resume_parse": self._mock_resume,
            "job_match": self._mock_match,
            "question_generate": self._mock_questions,
            "answer_evaluate": self._mock_answer,
            "report_generate": self._mock_report,
        }
        if task not in handlers:
            raise ValueError(f"未知的 Agent 任务类型：{task}")
        return schema.model_validate(handlers[task](user))

    # ---------- 各任务模拟输出 ----------

    def _mock_resume(self, user: str) -> dict[str, Any]:
        user = prompts.read_prompt_data(user)["resume_text"]
        skills = extract_keywords(user)
        email = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", user)
        name = re.search(r"(?:姓名|Name)[:：\s]*([\u4e00-\u9fa5A-Za-z]{2,4})", user)
        phone = re.search(r"1[3-9]\d{9}", user)
        seed = _seed(user)
        return {
            "name": name.group(1) if name else "张明",
            "email": email.group(0) if email else "zhangming@example.com",
            "phone": phone.group(0) if phone else "138****6666",
            "city": _pick(seed, ["北京", "上海", "杭州", "深圳", "广州"]),
            "years_of_experience": float(_pick(seed, [1, 2, 3, 4, 5, 8])),
            "job_status": _pick(seed, ["在职", "离职", "应届"]),
            "education": [
                {
                    "school": _pick(seed, ["清华大学", "北京大学", "浙江大学", "华中科技大学"]),
                    "degree": "本科",
                    "major": "计算机科学与技术",
                    "start_date": "2016-09",
                    "end_date": "2020-06",
                    "highlights": ["GPA 3.7/4.0", "校级优秀毕业生"],
                }
            ],
            "work_experience": [
                {
                    "company": _pick(seed, ["字节跳动", "阿里巴巴", "腾讯", "美团"]),
                    "title": f"{skills[0]} 开发工程师",
                    "start_date": "2021-07",
                    "end_date": "至今",
                    "description": f"负责核心业务系统研发，主要使用 {skills[0]} 及相关技术栈。",
                    "achievements": ["主导核心模块重构，性能提升 40%", "参与高并发场景稳定性建设"],
                }
            ],
            "projects": [
                {
                    "name": f"{skills[1] if len(skills) > 1 else skills[0]} 高并发服务",
                    "role": "核心开发",
                    "description": f"基于 {skills[0]} 构建的服务端项目，支撑日均百万级请求。",
                    "tech_stack": skills[:4],
                    "highlights": ["QPS 峰值 10w+，P99 延迟 < 200ms", "引入缓存与异步化改造"],
                }
            ],
            "skills": skills,
            "certificates": ["英语六级", "软考中级"],
            "self_evaluation": f"热爱技术，深耕 {skills[0]} 方向，具备良好的工程素养与团队协作能力。",
            "strengths": [f"{skills[0]} 基础扎实", "项目经验丰富", "学习能力强"],
            "weaknesses": ["系统设计经验仍需积累", "算法功底有待加强"],
            "target_directions": ["后端开发工程师", "基础架构工程师"],
        }

    def _mock_match(self, user: str) -> dict[str, Any]:
        data = prompts.read_prompt_data(user)
        skills = extract_keywords(str(data["parsed_resume"]))
        codes = [direction["code"] for direction in data["directions"]]
        names = {direction["code"]: direction["name"] for direction in data["directions"]}
        seed = _seed(user)
        matches = []
        for i, code in enumerate(codes):
            score = max(45, 92 - i * 7 - (seed + i) % 5)
            matches.append(
                {
                    "direction_code": code,
                    "direction_name": names.get(code, code),
                    "score": score,
                    "reasons": [
                        f"技能栈中的 {skills[0]} 与该方向核心要求高度契合",
                        f"具备 {len(skills)} 项相关技术关键词，覆盖岗位 JD 主要条目",
                        "项目经历与该方向的业务场景匹配度较高",
                    ],
                }
            )
        if not matches:
            matches = [
                {
                    "direction_code": "backend",
                    "direction_name": "后端开发工程师",
                    "score": 88,
                    "reasons": ["技术栈匹配", "项目经历相关"],
                }
            ]
        return {
            "matches": matches,
            "overall_analysis": f"候选人在 {skills[0]} 方向积累扎实，工程经验丰富；"
            f"建议优先投递与 {skills[0]} 强相关的岗位方向，同时关注新兴技术栈的横向拓展。",
        }

    def _mock_questions(self, user: str) -> dict[str, Any]:
        data = prompts.read_prompt_data(user)
        summary = data["resume_summary"]
        projects = prompts.resume_projects(summary)
        plan = prompts.question_coverage_plan(data["question_count"], bool(projects))
        skills = extract_keywords(summary)
        questions = []
        for i, slot in enumerate(plan):
            category = slot["category"]
            skill = skills[i % len(skills)]
            evidence: list[str] = []
            if category == "项目深挖":
                project = projects[0 if i == 1 else (1 % len(projects))]
                facts = project["facts"] or [project["name"]]
                fact = facts[0 if i == 1 else -1]
                evidence = [fact]
                angle = "关键技术难点、你的具体行动及验证结果" if i == 1 else "替代方案的取舍、失败边界及扩展限制"
                content = f"（模拟题）简历中的「{project['name']}」提到「{fact}」，请说明{angle}。"
                points = ["说明个人职责与问题背景", "解释方案原理及工程权衡", "提供验证过程与真实结果"]
                reference = "围绕该项目的真实事实，说明自己的职责、难点、方案选择、验证过程和结果；没有的数据请明确说明。"
            elif category == "技术基础":
                angle = "核心原理、适用场景与常见误区" if i == 0 else "资源管理、并发边界与故障风险"
                content = f"（模拟题）请解释 {skill} 的{angle}，并给出一个具体例子。"
                points = [f"准确解释 {skill} 的原理", "说明适用范围及限制", "用具体例子说明常见风险"]
                reference = f"先解释 {skill} 的关键机制，再给出适用与不适用场景，最后用一个具体例子说明边界和风险。"
            elif category == "场景实战":
                angle = "线上服务突然大量超时，如何定位、止损和验证恢复" if i == 2 else "跨区域故障导致部分请求重复，如何保证一致性并实施恢复演练"
                content = f"（模拟题）{skill} {angle}？"
                points = ["依据指标与日志建立排查假设", "给出止损与恢复方案", "验证恢复效果并预防复发"]
                reference = "先确认影响范围、延迟和错误指标，用日志验证假设，再限流或回滚止损；恢复后核对数据及指标并补充演练。"
            elif category == "系统设计":
                content = f"（模拟题）为 {skill} 相关服务设计高峰百万请求的系统，如何估算容量并权衡可靠性和成本？"
                points = ["明确需求并估算容量", "设计模块与数据流", "分析可靠性成本及扩展权衡"]
                reference = "明确吞吐、延迟和可靠性目标，估算峰值容量，设计模块、存储及缓存，再分析故障恢复、扩展和成本。"
            elif category == "行为面试":
                content = "（模拟题）请介绍一次团队技术分歧：你的行动、决策依据和最终结果是什么？"
                points = ["交代分歧背景与目标", "明确自己的行动和决策依据", "说明结果及反思"]
                reference = "按情境、任务、行动、结果说明一次真实分歧，具体介绍如何收集证据、协调沟通和复盘决策。"
            else:
                scenario = "有序事件流去重" if i == 1 else "海量日志中查找最高频的十个错误"
                content = f"（模拟题）请为{scenario}设计算法，分析复杂度与内存限制。"
                points = ["说明数据结构与算法步骤", "分析时间和空间复杂度", "覆盖边界情况与内存约束"]
                reference = "先确定输入规模和边界，选择合适数据结构并说明步骤，分析时间与空间复杂度，再用边界样例验证。"
            # Evidence is only attached when the skill was actually present in the resume.
            if not evidence and skill in summary and category in ("技术基础", "场景实战", "系统设计"):
                evidence = [skill]
            questions.append({
                **slot, "content": content, "reference_answer": reference,
                "expected_points": points, "resume_evidence": evidence,
            })
        return {"questions": questions}

    def _mock_answer(self, user: str) -> dict[str, Any]:
        data = prompts.read_prompt_data(user)
        answer = data["answer"]
        assessments = []
        for point in data["expected_points"]:
            met = point in answer
            assessments.append({
                "point": point, "status": "met" if met else "missing",
                "reason": "（模拟）回答逐字包含该要点；仅用于流程演示。" if met else "（模拟）未找到该要点的逐字内容，请补充具体解释。",
                "evidence": [point] if met else [],
            })
        met_count = sum(item["status"] == "met" for item in assessments)
        ratio = met_count / len(assessments) if assessments else 0
        missing = [item["point"] for item in assessments if item["status"] != "met"]
        evidence = [item["point"] for item in assessments if item["status"] == "met"]
        structure = 0 if not answer.strip() else (80 if re.search(r"首先|其次|最后|第一|第二|\n", answer) else 40)
        follow_up = None
        if data["allow_follow_up"] and missing and len(missing[0]) <= 500:
            follow_up = {
                "question": f"请针对「{missing[0]}」补充具体解释、依据及一个例子。",
                "target": missing[0], "expected_points": [missing[0]],
            }
        return {
            "rubric_version": "v2",
            "rubric": {
                "accuracy": {"score": round(100 * ratio), "reason": "（模拟）按要点的逐字覆盖比例计分，不代表真实技术正确性判断。", "evidence": evidence},
                "depth": {"score": round(70 * ratio), "reason": "（模拟）仅按明确覆盖的要点给出演示分，需真实模型评估原理和工程权衡。", "evidence": evidence},
                "structure": {"score": structure, "reason": "（模拟）依据回答是否为空和是否出现分段或顺序标记评估表达组织。", "evidence": [answer[:120]] if answer.strip() else []},
            },
            "point_assessments": assessments,
            "feedback": f"（模拟反馈）明确覆盖 {met_count}/{len(assessments)} 个要点。" + ("优先补充：" + missing[0] if missing else "继续用事实和例子解释各要点。"),
            "suggested_answer": data["reference_answer"] if data["reference_answer"] and data["reference_answer"].strip() else
                "（模拟参考回答）先说明结论，再逐项解释：" + ("；".join(data["expected_points"]) or "本题的概念、原理和实践依据") + "；最后给出具体例子和验证结果。",
            "priority_improvement": "优先补充：" + missing[0] if missing else "巩固已覆盖要点，补充可验证的事实与工程权衡。",
            "follow_up": follow_up,
        }

    def _mock_report(self, user: str) -> dict[str, Any]:
        data = prompts.read_prompt_data(user)
        user = data["direction_name"] + "\n" + data["qa_context"]
        skills = extract_keywords(user)
        seed = _seed(user)
        return {
            "summary": f"（模拟报告）候选人在本次模拟面试中整体表现良好，{skills[0]} 方向基础扎实，"
            f"项目经验表达较为完整；建议在系统设计深度与算法训练上持续投入，冲刺更高岗位。",
            "strengths": [
                f"{skills[0]} 技术基础扎实，核心概念掌握准确",
                "项目经历丰富，能结合实践阐述技术细节",
                "表达条理清晰，沟通能力较好",
            ],
            "improvements": [
                "系统设计题缺少容量估算与权衡分析",
                "部分回答停留在概念层面，缺少量化数据支撑",
                "算法复杂度分析不够严谨",
            ],
            "action_plan": [
                "每周完成 2 道系统设计题演练，输出设计文档",
                "整理个人项目中的性能数据与踩坑记录，形成案例库",
                "坚持 LeetCode 训练，重点突破中等难度题目",
            ],
        }
