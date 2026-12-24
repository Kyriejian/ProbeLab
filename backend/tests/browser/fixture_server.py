"""Short-lived, isolated local UI fixture with deterministic replies and real file tools."""
import os, sys, asyncio, time, threading
from pathlib import Path
from tempfile import TemporaryDirectory
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import uvicorn

def main():
    with TemporaryDirectory(prefix="deeplab-rea-ui-") as temp:
        os.environ["DEEPLAB_DATA_DIR"] = temp
        from app import config
        from app.main import app
        from app.agents import runtime
        from app.agents.llm_client import LLMResponse, ToolCallItem
        cfg = config.AppConfig(default_workspace=str(Path(temp) / "workspaces" / "default"))
        cfg.chat.api_key = "" if "--watch" in sys.argv else "fixture"
        cfg.chat.model = "Local-Test-Fixture"
        cfg.chat.base_url = "http://127.0.0.1:1"
        config.save_config(cfg)
        loop = "--loop" in sys.argv
        parallel = "--parallel" in sys.argv
        if parallel:
            from app import storage
            create = storage.create_conversation
            def seeded(**kwargs):
                row = create(**kwargs)
                (Path(row["cwd"]) / "sample.csv").write_text("x,y\n1,2\n2,NA\n3,4\n",encoding="utf8")
                return row
            storage.create_conversation = seeded
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=18768 if loop else 18767, access_log=False))
        def stop(delay):
            time.sleep(delay)
            server.should_exit = True
        def stop_after(delay):
            threading.Thread(target=stop, args=(delay,), daemon=True).start()
        turns = iter(["材料缺口已记录", "核对缺失值并输出汇总",
            ToolCallItem("write", "write_file", {"path":"sample.csv", "content":"x,y\n1,2\n2,NA\n3,4\n"}),
            ToolCallItem("read", "read_file", {"path":"sample.csv"}), "读取样本",
            "尚缺缺失值汇总 [E1]\nVERDICT: REVISE",
            ToolCallItem("stat", "profile_table", {"path":"sample.csv"}), "已计算缺失率并输出统计文件",
            "对照统计结果 [E2]\nVERDICT: PASS", "本地集成测试已完成，样本 y 列存在一个缺失值。"])
        if loop:
            next(turns)
        async def fixture(**kwargs):
            await asyncio.sleep(.19)
            if parallel:
                tail = kwargs["messages"][-1]
                task = tail["content"]
                if tail["role"] == "tool":
                    return LLMResponse(text="已完成工具核对，数据 3 行，缺失 1 项。")
                if "你是 证据核对" in task or "你是 独立分析" in task:
                    tool = "read_file" if "你是 证据核对" in task else "profile_table"
                    return LLMResponse(tool_calls=[ToolCallItem(tool,tool,{"path":"sample.csv"})])
                if "你是 交叉验证" in task:
                    return LLMResponse(text="核对两项上游结果一致。")
                if "VERDICT:" in task:
                    return LLMResponse(text="已核实 [E1] [E2]\nVERDICT: PASS")
                if "调度器的最终判定" in task:
                    stop_after(22)
                    return LLMResponse(text="本地集成测试已完成，三个任务验证结束。")
                return LLMResponse(text="已准备。")
            item = next(turns)
            if isinstance(item, ToolCallItem):
                return LLMResponse(tool_calls=[item])
            if loop and "VERDICT: PASS" in item:
                item = "CHECK 1: PASS [E2]\nCHECK 2: PASS [E2]\n" + item
            elif loop and "VERDICT: REVISE" in item:
                item = "CHECK 1: PASS [E1]\nCHECK 2: REVISE 需要依据\n" + item
            if item.startswith("本地集成"):
                stop_after(22)
            return LLMResponse(text=item)
        runtime.complete_chat = fixture
        stop_after(145 if "--train" in sys.argv else 100)
        server.run()

if __name__ == "__main__":
    main()
