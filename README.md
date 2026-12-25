# 团队进度（team-board）

Orca 面板：看每个 bot 在做什么、每张开发卡走到哪一步，自带整套工作流。支持 Mac；Windows 已适配，还没实机试过。

## 安装

1. 装好 Orca（1.4.246 或更新），在设置里打开命令行工具。准备好自己的 Claude、OpenCode、Antigravity 账号。
2. 安装。它会列出要的权限和一条带 `--approve` 的命令，照着再运行一次：

   ```bash
   orca plugin install annual30k/team-board
   ```

3. 在 Orca 右侧打开“团队进度”，照页面上的步骤做完。

同名 bot 的设定会换成这里的，旧的会先备份。面板会以你的用户权限在电脑上运行程序。

## 更新

```bash
orca plugin update annual30k.team-board
```

更新后打开面板，出现“工作流有新版”时点“更新”。

## 许可

自己写的部分用 [MIT 许可](LICENSE)。包里别人写的设计资料按各自的许可，来源见 [第三方资料.md](第三方资料.md)。
